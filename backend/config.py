"""Central configuration and safe .env loading for InsuraLife.
Enforces strict security boundaries when INSURALIFE_ENV=production.
"""
from __future__ import annotations
import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_ROOT.parent
DEMO_FALLBACK_SECRET = "ONLY-DEMO-CHANGE-BEFORE-ANY-REAL-DEPLOYMENT"

# Automatically load backend/.env without overriding explicit environment variables
# (important so pytest and container/host env vars always take precedence).
load_dotenv(BACKEND_ROOT / ".env", override=False)


@dataclass(frozen=True)
class Settings:
    env: str
    mode: str  # PUBLIC_DEMO | SANDBOX | PRODUCTION
    demo_mode: bool
    sandbox_provider_enabled: bool
    state_dir: Path
    files_dir: Path
    db_path: Path
    jwt_secret: str
    jwt_exp_hours: int
    ollama_model: str
    ollama_url: str
    telephony_provider: str
    malware_scan_cmd: str
    external_issuer_api_url: str
    rate_limit_per_min: int
    cors_origins: tuple[str, ...]
    max_upload_bytes: int


def load_settings() -> Settings:
    env = os.environ.get("INSURALIFE_ENV", "demo").strip().lower()
    raw_mode = os.environ.get("INSURALIFE_MODE", "").strip().upper()
    if raw_mode in {"PUBLIC_DEMO", "SANDBOX", "PRODUCTION"}:
        mode = raw_mode
        if mode == "PRODUCTION":
            env = "production"
    else:
        mode = "PRODUCTION" if env == "production" else ("SANDBOX" if env == "sandbox" else "PUBLIC_DEMO")

    is_prod = (env == "production") or (mode == "PRODUCTION")
    allow_demo_raw = os.environ.get("INSURALIFE_ALLOW_DEMO_MODE", "false" if is_prod else "true").strip().lower()
    demo_mode = (allow_demo_raw in {"1", "true", "yes"}) and not is_prod
    sandbox_provider_enabled = not is_prod

    jwt_secret = os.environ.get("INSURALIFE_JWT_SECRET", "").strip()
    if is_prod:
        if not jwt_secret or jwt_secret == DEMO_FALLBACK_SECRET or len(jwt_secret) < 32:
            raise RuntimeError(
                "INSURALIFE_ENV=production / INSURALIFE_MODE=PRODUCTION requires INSURALIFE_JWT_SECRET (>=32 chars, never the demo fallback)."
            )
    else:
        if not jwt_secret:
            jwt_secret = DEMO_FALLBACK_SECRET

    state_dir = Path(os.environ.get("INSURALIFE_STATE_DIR", str(BACKEND_ROOT / "runtime")))
    state_dir.mkdir(parents=True, exist_ok=True)
    files_dir = state_dir / "private_uploads"
    files_dir.mkdir(parents=True, exist_ok=True)

    origins_raw = os.environ.get("INSURALIFE_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    origin_list = [o.strip() for o in origins_raw.split(",") if o.strip()]
    render_url = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if render_url and render_url not in origin_list:
        origin_list.append(render_url)
    cors_origins = tuple(origin_list)

    return Settings(
        env=env,
        mode=mode,
        demo_mode=demo_mode,
        sandbox_provider_enabled=sandbox_provider_enabled,
        state_dir=state_dir,
        files_dir=files_dir,
        db_path=state_dir / "insuralife.db",
        jwt_secret=jwt_secret,
        jwt_exp_hours=int(os.environ.get("INSURALIFE_JWT_EXP_HOURS", "8")),
        ollama_model=os.environ.get("OLLAMA_MODEL", "").strip(),
        ollama_url=os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").strip().rstrip("/"),
        telephony_provider=os.environ.get("TELEPHONY_PROVIDER", "").strip(),
        malware_scan_cmd=os.environ.get("MALWARE_SCAN_CMD", "").strip(),
        external_issuer_api_url=os.environ.get("EXTERNAL_ISSUER_API_URL", "").strip(),
        rate_limit_per_min=int(os.environ.get("INSURALIFE_RATE_LIMIT_PER_MIN", "180")),
        cors_origins=cors_origins,
        max_upload_bytes=10 * 1024 * 1024,
    )
