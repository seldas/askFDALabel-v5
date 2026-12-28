---
name: verify-and-deploy
description: Pre-commit verification, security checklist, container restart, and health validation workflow for AskFDALabel v5 changes.
---

# Verify Changes & Restart Services

There is no automated test suite (`pytest`/`vitest`) in this repository. Always run this verification workflow before committing or pushing.

## 1. Security Sanity Check (Diff Review)

Before staging, verify your diff preserves all repo security invariants:
- **No secret leaks:** Never log passwords, API keys, or raw `EnvService` config (always use `EnvService.redact_config()`).
- **CORS (`backend/app.py`):** Never enable `supports_credentials=True` alongside wildcard `origins='*'`.
- **Auth & MCP:** Invalid explicit API keys must return `401` (never fall back to cookies); `/api/mcp` rejects `?api_key=`, blocks `guest`, and enforces same-origin CSRF checks on session POSTs.
- **No hardcoded paths/secrets:** No machine-specific `file:///d:/...` doc links, no hardcoded `/fdalabel-v3` in backend links, no secrets committed outside `.env` (gitignored).
- **Modularity:** Check line counts (`wc -l`) on new/edited files — keep files ≤ 500 lines where practical.

## 2. Backend Verification

```bash
# Compile all modified Python files
python3 -m py_compile <modified_backend_files>

# Verify Flask app boots and schema drift check passes
docker exec fdalabel-v3-backend python -c "
from app import create_unified_app
app = create_unified_app()
print('Routes loaded:', len(list(app.url_map.iter_rules())))
"
```

## 3. Frontend Verification

```bash
# TypeScript strict type check (tsc --noEmit)
docker exec fdalabel-v3-frontend npm run lint
```

## 4. Restart & Health Check (When Backend/Celery Changed)

```bash
docker restart fdalabel-v3-backend fdalabel-v3-celery
sleep 3
curl -sf http://localhost:8842/health && echo ""
curl -sf http://localhost:8842/api/mcp && echo ""
docker ps --filter "name=fdalabel-v3" --format '{{.Names}} {{.Status}}'
```

*(Next.js dev container hot-reloads frontend changes automatically; restart `fdalabel-v3-frontend` only if `next.config.ts` or `package.json` changed.)*

## 5. Clean Git Delivery

- Review `git status -sb` and `git diff --stat`.
- Update `documents/AI_CODEBASE_MAP.md` or `AGENTS.md` if blueprints, pages, skills, or scripts changed.
- Commit in cohesive, logically grouped commits (backend / frontend / docs) so any change can be reverted cleanly.
