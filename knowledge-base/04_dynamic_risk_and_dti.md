# Dynamic risk assessment — demonstration methodology

## Synthetic health-risk index
The InsuraLife training version uses a transparent rules-based index to show how verified baseline laboratory fields and a later confirmed event can change a stored score. It is NOT an ML prediction, validated clinical risk probability, medical diagnosis, or actuarial premium model. The code makes its increments visible in backend/engine.py. To claim medical or actuarial accuracy, a real project needs representative labelled clinical/outcome datasets, external validation, discrimination and calibration metrics, bias testing, uncertainty estimates and professional validation.

## Why longitudinal change matters
Two patients of the same age can have different health profiles; their coverage needs may also differ. The platform stores an initial verified risk index and later compares it with a new source-verified event report. It never silently changes a previously issued contract or pays earlier claims using newly recommended limits. Case history and evidence references should be auditable.

## Document RAS versus DTI versus health risk
Report Authenticity Score (RAS): a provisional indicator of strength of source authenticity evidence. It never overrides a source contradiction.
Data Trust Index (DTI): a separate proposed metric for completeness and reliability of the longitudinal evidence set. This version does not yet implement a validated composite DTI formula; do not claim it does.
Health risk index: a separate teaching metric representing configured health findings. It must never be presented as a calibrated chance of a heart attack, policy rejection or a legitimate premium calculation.

## Decision explanation
The user should see prior score, updated score, what new verified evidence changed, applicable product rule, earliest eligible review date, product options, and consent/underwriting requirements. LLM and RAG help phrase and cite the rationale; deterministic policy rules are responsible for eligibility.
