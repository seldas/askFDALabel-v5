---
name: add-backend-endpoint
description: Add or modify Flask API endpoints in AskFDALabel v5 following domain module boundaries, bare backend imports, auth/security invariants, and container verification.
---

# Add or Modify a Backend Endpoint

## 1. Choose the Right Module (Target ≤ 500 Lines/File)

- **Dashboard endpoints (`/api/dashboard/*`):** Place in the matching domain module under `backend/dashboard/routes/api/`:
  - `history_deep_dive.py`, `meddra.py`, `faers.py`, `ai_examine.py`, `annotations_history.py`, `favorites.py`, `projects_labelings.py`, `ae_reports.py`, `toxicity.py`, `pv_profile.py`, `tasks_admin.py`.
  - If adding a new domain file, import it in `backend/dashboard/routes/api/__init__.py` and update `documents/AI_CODEBASE_MAP.md`.
- **Feature module endpoints:** Add to the matching blueprint (`backend/<feature>/blueprint.py`) registered in `backend/app.py::create_unified_app()`.
- **REST v1 endpoints (`/api/v1/*`):** Edit `backend/api_service/blueprint.py`.

## 2. Import & Decorator Rules

1. **Bare imports only:** Import rooted at `backend/` (e.g., `from database import db`, `from dashboard.services.fdalabel_db import FDALabelDBService`). Never use `from backend...`.
2. **Decorator order:** Always place `@login_required` **above** `@require_feature('<key>')` (and `@api_bp.route(...)` at the top).
3. **Admin checks:** Verify `current_user.is_admin` explicitly and return `403` otherwise.
4. **Rate limiting:** For expensive or public endpoints, apply `@rate_limit(config_key='RATELIMIT_...')` from `dashboard.services.rate_limiter`.

## 3. Security & Reliability Checklist

- Validate `request.get_json(silent=True)` is a `dict` before reading fields; return `400` on invalid input.
- Never log secrets (`password`, `api_key`, `custom_llm_key`); use `EnvService.redact_config()` when logging config.
- Set `response.headers['Cache-Control'] = 'no-store'` on responses containing credentials or sensitive admin settings.
- Use parameterized SQL (`%s` / SQLAlchemy bindparams) — never interpolate user input into SQL strings.
- For missing SPL XML, resolve via `FDALabelDBService.resolve_spl_xml()` and return `404` with `fda_client.label_not_found_payload()` (no DailyMed fallback).
- For API-key endpoints, use `_extract_user_by_api_key()` from `api_service.blueprint` so invalid keys never fall back to cookies.

## 4. Verification

```bash
# 1. Syntax check
python3 -m py_compile <modified_files>

# 2. Verify route registration inside running container
docker exec fdalabel-v3-backend python -c "
from app import create_unified_app
app = create_unified_app()
for r in sorted(app.url_map.iter_rules(), key=lambda x: x.rule):
    if '<your_path_fragment>' in r.rule:
        print(r.endpoint, sorted(r.methods), r.rule)
"

# 3. Restart backend & verify health
docker restart fdalabel-v3-backend && curl -sf http://localhost:8842/health
```
