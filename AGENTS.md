# AGENTS.md

Operational and architectural guide for AI coding agents working in **AskFDALabel v5**.

> **Fastest Orientation:** Read [documents/AI_CODEBASE_MAP.md](documents/AI_CODEBASE_MAP.md) first for a single-file task-to-file jump table across all backend blueprints, dashboard API modules, frontend pages, and database scripts.

## Prerequisite: `.env` must exist

`backend/dashboard/config.py` raises `ValueError` at **import time** if `DATABASE_URL` (or the `PG_*` parts) is unset. Nothing in the backend imports without a repo-root `.env` — not the app, not Celery, not `backend/database/scripts/*`. Copy `.env.template` to `.env` first.

All backend entry points load `.env` from the **repo root** (`Path(__file__).parents[N] / '.env'`), never from CWD.

## Commands

### Server execution (Two official methods)

#### Method 1: `start_server.py` orchestrator (Recommended)
`start_server.py` generates `docker-compose.yml` from `.env` and invokes `docker compose`:

```bash
python start_server.py --mode dev          # Hot reload (HMR), ports 8841 (web) + 8842 (api)
python start_server.py --mode prod         # Production build, nginx on :80 / :443
python start_server.py --mode dev --down   # Stop and clean up containers
python start_server.py --mode dev --dry-run # Write docker-compose.yml only
```

Other flags: `--efficient`, `--local-db true|false`, `--build`, `--rapid`.

#### Method 2: Standard Docker Compose
```bash
docker compose up -d
docker compose down
docker compose logs -f
```

Backend health check: `http://localhost:8842/health`. MCP endpoint info: `http://localhost:8842/api/mcp`.

### Celery (required for admin/import tasks)

Run from **`backend/`**, not the repo root (there is no `backend/__init__.py`):

```bash
cd backend && celery -A celery_app.celery worker --loglevel=info          # Mac/Linux
cd backend && celery -A celery_app.celery worker --loglevel=info --pool=solo  # Windows
```

### Database initialization

Numbered, idempotent scripts run from the repo root:

```bash
python backend/database/scripts/db_02_init_labeling_schema.py   # labeling tables + pg_trgm indexes + unii_chem_struct
python backend/database/scripts/db_03_init_public_schema.py
python backend/database/scripts/db_04_import_orange_book.py     # RLD/RS identification
python backend/database/scripts/db_05_import_epc_indexing.py    # Deep Dive pharmacologic class
python backend/database/scripts/db_06_create_admin.py
python backend/database/scripts/db_07_import_labels.py --force --skip-unpack
python backend/database/scripts/db_11_import_dili_reference.py   # DILI Rule-of-Two reference set
python backend/database/scripts/db_14_import_unii_structures.py  # FDA UNII SMILES for local RDKit search
```

Also available (see `backend/database/scripts/README.md` for full catalog):
- **Core imports:** `db_08_import_archive_labels.py`
- **Maintenance (`maintenance/`):** `db_09_update_columns.py`, `db_13_repair_spl_versions.py`, `sync_schema.py`, `pg_fix_identity.py`, `pg_import_csv.py`
- **Diagnostics (`diagnostics/`):** `check_schema.py`, `check_sum_spl_cols.py`, `list_tables_pg.py`, `debug_admin.py`
- **Legacy (`legacy/`):** `db_12_drop_fulltext_search.py` (one-way migration), `add_is_admin_column.py`, `update_user_schema.py`, `fix_favorite_columns.py`, `migrate_webtest_to_pg.py`

### Verification & linting

There is no automated test suite (`pytest`/`jest`/`vitest`) in this repo. Verify changes by:
- **Backend:** `python3 -m py_compile <files>` and exercising routes/logic inside `fdalabel-v3-backend` (`docker exec fdalabel-v3-backend python -c "..."`).
- **Frontend:** `cd frontend && npm run lint` (or `docker exec fdalabel-v3-frontend npm run lint`), which runs `tsc --noEmit`.

## Architecture

### One Flask app assembled from a factory + blueprints

`backend/app.py::create_unified_app()` calls `dashboard.create_app()` (base app, extensions, auth, SAML, `/api/dashboard/*`), then registers all feature blueprints:

| Prefix | Source | Purpose |
|---|---|---|
| `/api/dashboard` | `backend/dashboard/routes/api/` (12 domain modules) + `main.py` | Core workspace, history, MedDRA/FAERS, AE reports, toxicity, PV profile, tasks, admin settings |
| `/api/dashboard/auth` | `backend/dashboard/routes/auth.py` + `saml.py` | Session auth, API key lifecycle, SAML SSO |
| `/api/dashboard/admin` | `backend/dashboard/routes/admin.py` | Users, admin API keys, feature gates, token usage, DB maintenance |
| `/api/dashboard/ro2` | `backend/dashboard/routes/ro2.py` | DILI Rule-of-Two endpoints |
| `/api/search` | `backend/search/blueprint.py` + `agent_loop.py` | Label Copilot agent loop & DB-first search/chat |
| `/api/mcp` | `backend/search/mcp_server.py` | Streamable HTTP MCP v2.0 server (tools, prompts, resources) |
| `/api/v1` | `backend/api_service/blueprint.py` | Public/API-key REST v1 labeling & PV profile service |
| `/api/chemsearch` | `backend/chemsearch/blueprint.py` | RDKit structure search (Oracle + PostgreSQL `unii_chem_struct` fallback) |
| `/api/drugtox` | `backend/drugtox/blueprint.py` | DrugTox intelligence endpoints |
| `/api/labelcomp` | `backend/labelcomp/blueprint.py` | Side-by-side & version label comparison |
| `/api/labelquery` | `backend/labelquery/blueprint.py` | Criteria query builder & Oracle/PG compiler |
| `/api/localquery` | `backend/localquery/blueprint.py` | Local PostgreSQL query workspace |
| `/api/device` | `backend/device/blueprint.py` | openFDA 510(k), PMA, recalls, MAUDE |
| `/api/image-analysis` | `backend/dashboard/routes/image_analysis.py` | Active SPL image proxy, OCR/read & processing endpoints (used by `image-review`) |
| `/api/image-review` | `backend/image_review/blueprint.py` | Labeling Visual Review (artwork diff & consistency; shares media helpers with `image_analysis`) |
| `/api/webtest` | `backend/webtest/blueprint.py` | WebTest regression runner |

### Backend imports are rooted at `backend/`

Modules import bare without a `backend.` prefix (`from dashboard.config import Config`, `from database import db`, `from search.mcp_tools import ...`). There is no `backend/__init__.py`. Always run Python with `backend/` as CWD or `PYTHONPATH=backend`.

### Frontend path-prefix handling (`FetchPrefix.tsx`)

The app serves under a base path (`/fdalabel-v3`) with the API under `/fdalabel-v3_api`:
- `frontend/next.config.ts` — sets `basePath`/`assetPrefix` from `NEXT_PUBLIC_APP_BASE` and rewrites `/api/:path*` + `${API_BASE}/api/:path*` to Flask.
- `frontend/app/utils/appPaths.ts` — exports `APP_BASE`, `API_BASE`, `DASHBOARD_BASE`, `withAppBase()`, `withApiBase()`.
- `frontend/app/FetchPrefix.tsx` — globally monkey-patches `window.fetch` / `window.open` and rewrites DOM `href`/`src`/`srcset`.

**Rule:** Write plain paths like `/api/dashboard/foo` in component code. Never hand-prefix with `withApiBase()` or `withAppBase()` on `fetch()` calls or registry `href`s.

### Two PostgreSQL schemas in one database

- **`labeling`** — SPL metadata & structure tables: `sum_spl` (`DrugLabel`), `active_ingredients_map`, `epc_map`, `substance_indexing`, `processed_zips`, `query_options_cache`, `unii_chem_struct`. There is **no DB full-text search** (`spl_sections` and TSVECTOR columns were dropped); label bodies are read from SPL XML on disk via `sum_spl.local_path`.
- **`public`** — application tables: users, projects, favorites, annotations, MedDRA hierarchy, PGx, DrugTox, Orange Book, `system_tasks`, `feature_gates`, `token_usage`, `examine_prompts`, PV profiles.

All SQLAlchemy models live in `backend/database/models.py`. `labeling` tables are created via raw DDL in `db_02_init_labeling_schema.py`; `public` tables are created by `db.create_all()` on startup inside `create_app()`.

### Label Copilot & MCP Server (`backend/search/`)

- `agent_loop.py` — Label Copilot tool-calling loop reusing `DEFAULT_REGISTRY` tools.
- `mcp_server.py` — Streamable HTTP MCP v2.0 (`2025-06-18`) endpoint at `/api/mcp` with `tools/*`, `prompts/*`, `resources/*`.
- `mcp_tools.py` & `mcp_advanced_tools.py` — Core and advanced tools (`search_by_structure`, `audit_class_labeling`, `search_within_labels` with ReDoS & timeout guards).
- `mcp_protocol_extras.py` — Server instructions, tool annotations, regulatory workflow prompts, and `fdalabel://` resources.

### Long-running work: `SystemTask` + Celery

`TaskService.create_task()` writes a `SystemTask` row and dispatches `execute_generic_task`, which imports `(module_name, function_name)` from `backend/admin/tasks/` and passes `task_id` first.

### AI provider routing & runtime settings

- `AIClientFactory.get_client()` (`backend/dashboard/services/ai_handler.py`) routes per request (`gemini`, `elsa`, OpenAI-compatible `llama`/`vllm`/`ollama`/`customized`) and records every call to `TokenUsage`.
- `EnvService` (`backend/dashboard/services/env_service.py`) stores runtime DB/Oracle/LLM overrides at `ENV_SETTINGS_PATH` (defaulting to `/data/config/env_settings.json` in Docker or `<repo_root>/data/config/env_settings.json` locally), writes atomically with `0600` permissions, and redacts secret fields before logging. `ai_model_provider` is always overridden by `DEFAULT_AI_MODEL`.
- `Config` rewrites `@db:` → `@localhost:` in `DATABASE_URL` when `/.dockerenv` is absent.

### Security invariants

- **CORS (`backend/app.py`):** Never combine `origins='*'` with `supports_credentials=True`. Credentials are enabled only for explicit `CORS_ORIGINS` allowlists.
- **API Keys (`backend/api_service/blueprint.py`):** `_extract_user_by_api_key()` never falls back to browser cookies when an explicit invalid/inactive API key is presented. `/api/mcp` rejects `?api_key=` query params, blocks `guest`, enforces same-origin CSRF checks on cookie sessions, caps batch size (`MCP_MAX_BATCH_SIZE`), and applies `@rate_limit(config_key='RATELIMIT_MCP')`.
- **Feature Gates (`backend/dashboard/services/feature_gates.py`):** Always enforced in three places (`guards.py`, `RequireFeature.tsx`, `platform/registry.ts`). **Never cache gates across requests** (memoize on `flask.g` only).

### Tool catalog & label XML resolution

- **One tool catalog:** Add UI tools solely in `frontend/app/platform/registry.ts` (URL builders in `platform/context.ts`, availability filtering in `ToolLauncher.tsx`).
- **SPL XML cascade (`FDALabelDBService.resolve_spl_xml`):** Local file via `sum_spl.local_path` (`.zip` → `data/spl_storage`, else `data/spl_storage_archived`) → sibling row for same `set_id` → Oracle `druglabel.spl.spl_xml` (`force_local=True` stops before Oracle). No DailyMed fallback; return 404 with `fda_client.label_not_found_payload()`.

## Repo & AI-Readability Conventions

- **Keep modules concise (target ≤ 500 lines per file):** Split large route files into blueprint subpackages (see `backend/dashboard/routes/api/`) and large React pages into panel components + hooks (see `frontend/app/management/`).
- **Tool-agnostic AI Development Skills (`.agents/skills/`):** Reusable task procedures live in [`.agents/skills/README.md`](.agents/skills/README.md) using the open `SKILL.md` format (shared across Antigravity, Codex, Claude Code, Cursor, Windsurf, and Copilot):
  - `add-backend-endpoint` — Adding/modifying Flask routes & security checks
  - `add-frontend-tool` — Adding Next.js pages, tool registry entries, and `FetchPrefix` rules
  - `add-feature-gate` — Role/guest feature gate 3-place sync (never cache across requests)
  - `add-mcp-tool` — Extending `/api/mcp` tools/prompts/resources & Label Copilot
  - `add-db-change` — Dual-schema (`public`/`labeling`) changes, scripts layout, Celery tasks
  - `verify-and-deploy` — Pre-commit checks, container restarts, and health verification
  - `update_db` — Downloading & importing public FDA datasets (Orange Book, EPC, DailyMed SPL, UNII)
- **`documents/` is the master docs hub** — keep [documents/AI_CODEBASE_MAP.md](documents/AI_CODEBASE_MAP.md) updated when adding new blueprints, pages, or database scripts.
- **`data/` and repo-root `database/` are gitignored:** `data/` holds local SPL storage, uploads, and downloads; repo-root `database/pgdata` is the local Docker PostgreSQL volume (distinct from `backend/database/` which contains SQLAlchemy models & DB scripts).
- **Intentional `v3` identifiers:** AskFDALabel v5 intentionally keeps `/fdalabel-v3`, `/fdalabel-v3_api`, `fdalabel-v3-*` container names, and `start_fdalabelv3.sh` for backwards compatibility with production proxies and bookmarks — do not rename them.
- **No legacy vanilla-JS bundles:** All frontend code is TypeScript/React (`frontend/app/`).
