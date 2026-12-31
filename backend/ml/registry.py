"""Model registry, version-resilient artifact loading, and rollback support.

Protects against cross-environment scikit-learn pickle/joblib incompatibility:
if a serialized `.joblib` checkpoint was trained with a different `scikit-learn` version
or raises an `InconsistentVersionWarning` / unpickle error, `load_active_bundle()`
automatically rebuilds the deterministic UCI Heart Disease model locally with the
installed `scikit-learn` version and caches it in memory.
"""
from __future__ import annotations
from datetime import datetime, timezone
from importlib import metadata as importlib_metadata
import json
from pathlib import Path
import sys
import threading
import warnings

ARTIFACTS_DIR = Path(__file__).resolve().parent / "artifacts"
REGISTRY_PATH = ARTIFACTS_DIR / "registry.json"

_REGISTRY_LOCK = threading.RLock()
_BUNDLE_CACHE: dict[str, tuple[str, dict]] = {}


def _installed_sklearn_version() -> str:
    sk = sys.modules.get("sklearn")
    if sk is not None:
        return getattr(sk, "__version__", "unknown")
    try:
        return importlib_metadata.version("scikit-learn")
    except Exception:
        try:
            import sklearn
            return sklearn.__version__
        except Exception:
            return "unknown"


def _probe_bundle(bundle: dict) -> bool:
    """Verify the unpickled sklearn estimators can execute predict_proba cleanly."""
    try:
        import pandas as pd

        lab_cols = bundle["lab_subset_features"]
        full_cols = bundle["full_features"]
        X_lab = pd.DataFrame([[50.0, 130.0, 210.0, 0.0]], columns=lab_cols)
        _ = float(bundle["calibrated_lab"].predict_proba(X_lab)[0, 1])
        X_full = pd.DataFrame([[bundle["feature_medians"][c] for c in full_cols]], columns=full_cols)
        _ = float(bundle["calibrated_full"].predict_proba(X_full)[0, 1])
        return True
    except Exception:
        return False


def _rebuild_for_current_sklearn(desired_active: str | None = None) -> dict | None:
    """Rebuild deterministic UCI model artifacts cleanly for the locally installed scikit-learn version."""
    with _REGISTRY_LOCK:
        try:
            import joblib
            import sklearn
            from ml.train import train_and_register

            train_and_register()
            if desired_active and REGISTRY_PATH.exists():
                reg = json.loads(REGISTRY_PATH.read_text(encoding="utf8"))
                if desired_active in reg.get("models", {}) and reg.get("active_version") != desired_active:
                    rollback_model(desired_active)
            if REGISTRY_PATH.exists():
                reg = json.loads(REGISTRY_PATH.read_text(encoding="utf8"))
                active = reg.get("active_version")
                meta = reg.get("models", {}).get(active)
                if meta:
                    artifact_path = ARTIFACTS_DIR / meta["artifact_file"]
                    if artifact_path.exists():
                        bundle = joblib.load(artifact_path)
                        if _probe_bundle(bundle):
                            _BUNDLE_CACHE[active] = (sklearn.__version__, bundle)
                            return bundle
        except Exception:
            return None
        return None


def get_registry() -> dict:
    sk_ver = _installed_sklearn_version()
    if not REGISTRY_PATH.exists():
        return {
            "available": False,
            "active_version": None,
            "models": {},
            "installed_sklearn_version": sk_ver,
            "note": "No trained ML checkpoint found. Run `python ml/train.py` to train and register models.",
        }
    reg = json.loads(REGISTRY_PATH.read_text(encoding="utf8"))
    active = reg.get("active_version")
    card = None
    if active and active in reg.get("models", {}):
        card_path = ARTIFACTS_DIR / reg["models"][active]["card_file"]
        if card_path.exists():
            card = json.loads(card_path.read_text(encoding="utf8"))
    return {"available": True, "installed_sklearn_version": sk_ver, **reg, "active_model_card": card}


def load_active_bundle() -> tuple[dict | None, str | None]:
    with _REGISTRY_LOCK:
        import joblib
        import sklearn

        if not REGISTRY_PATH.exists():
            rebuilt = _rebuild_for_current_sklearn()
            if rebuilt:
                return rebuilt, None
            return None, "MODEL_UNAVAILABLE"

        reg = json.loads(REGISTRY_PATH.read_text(encoding="utf8"))
        active = reg.get("active_version")
        meta = reg.get("models", {}).get(active)
        if not meta:
            return None, "MODEL_UNAVAILABLE"

        cached = _BUNDLE_CACHE.get(active)
        if cached and cached[0] == sklearn.__version__:
            return cached[1], None

        artifact_path = ARTIFACTS_DIR / meta["artifact_file"]
        needs_rebuild = False
        bundle = None

        if not artifact_path.exists():
            needs_rebuild = True
        elif reg.get("sklearn_version") and reg.get("sklearn_version") != sklearn.__version__:
            needs_rebuild = True
        else:
            try:
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always")
                    bundle = joblib.load(artifact_path)
                version_warn = any(
                    "InconsistentVersionWarning" in type(w.message).__name__
                    or "Trying to unpickle estimator" in str(w.message)
                    for w in caught
                )
                if version_warn or not isinstance(bundle, dict) or not _probe_bundle(bundle):
                    needs_rebuild = True
                elif bundle.get("sklearn_version") and bundle.get("sklearn_version") != sklearn.__version__:
                    needs_rebuild = True
            except Exception:
                needs_rebuild = True

        if needs_rebuild:
            rebuilt = _rebuild_for_current_sklearn(desired_active=active)
            if rebuilt is not None:
                return rebuilt, None
            if bundle is not None and _probe_bundle(bundle):
                _BUNDLE_CACHE[active] = (sklearn.__version__, bundle)
                return bundle, None
            return None, "MODEL_INCOMPATIBLE_OR_UNAVAILABLE"

        _BUNDLE_CACHE[active] = (sklearn.__version__, bundle)
        return bundle, None


def rollback_model(target_version: str | None = None) -> dict:
    with _REGISTRY_LOCK:
        if not REGISTRY_PATH.exists():
            raise FileNotFoundError("Model registry does not exist")
        reg = json.loads(REGISTRY_PATH.read_text(encoding="utf8"))
        models = reg.get("models", {})
        target = target_version or reg.get("previous_version")
        if not target or target not in models:
            raise ValueError(f"Unknown rollback target version: {target}")
        old_active = reg.get("active_version")
        if old_active in models:
            models[old_active]["status"] = "ROLLBACK_CANDIDATE"
        models[target]["status"] = "ACTIVE"
        reg["previous_version"] = old_active
        reg["active_version"] = target
        reg["updated_at"] = datetime.now(timezone.utc).isoformat()
        REGISTRY_PATH.write_text(json.dumps(reg, indent=2), encoding="utf8")
        _BUNDLE_CACHE.clear()
        return get_registry()
