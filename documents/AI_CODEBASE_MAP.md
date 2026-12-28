# AI Codebase Map — AskFDALabel v5

A single-read, token-efficient map of the entire repository so AI agents and developers can jump straight to the right file without broad grepping.

---

## 1. Task → File Quick Jump Table

| If you need to… | Open these exact files |
|---|---|
| Change Flask startup, CORS, security headers, global error handlers | `backend/app.py`, `backend/dashboard/__init__.py`, `backend/dashboard/config.py` |
| Edit login, password, personal API key, or SAML SSO | `backend/dashboard/routes/auth.py`, `backend/dashboard/routes/saml.py` |
| Edit admin users, admin API keys, feature gates, token usage, DB uploads | `backend/dashboard/routes/admin.py`, `backend/dashboard/services/feature_gates.py` |
| Edit core dashboard API endpoints (`/api/dashboard/*`) | Pick the domain module in **Section 2** (`backend/dashboard/routes/api/*.py`) |
| Edit Label Copilot prompt/loop or MCP v2.0 server/tools | `backend/search/agent_loop.py`, `backend/search/mcp_server.py`, `backend/search/mcp_tools.py`, `backend/search/mcp_advanced_tools.py`, `backend/search/mcp_protocol_extras.py` |
| Edit REST v1 API (`/api/v1/*`) or API-key auth extraction | `backend/api_service/blueprint.py` |
| Edit RDKit chemical structure search (Oracle + local PG UNII) | `backend/chemsearch/blueprint.py`, `backend/search/mcp_advanced_tools.py`, `backend/database/scripts/db_14_import_unii_structures.py` |
| Edit SPL XML resolution or DB connection routing | `backend/dashboard/services/fdalabel_db.py`, `backend/dashboard/services/env_service.py` |
| Edit AI provider routing or token usage recording | `backend/dashboard/services/ai_handler.py` |
| Edit rate limiting or route permission guards | `backend/dashboard/services/rate_limiter.py`, `backend/dashboard/routes/guards.py` |
| Add/modify SQLAlchemy models (`public` or `labeling`) | `backend/database/models.py` (+ `backend/database/scripts/db_02_init_labeling_schema.py` for `labeling` DDL) |
| Add/modify background Celery import jobs | `backend/celery_app.py`, `backend/dashboard/services/task_service.py`, `backend/admin/tasks/` |
| Add a new UI tool to header, `/tools`, or label toolbox | `frontend/app/platform/registry.ts`, `frontend/app/platform/context.ts` |
| Edit frontend base-path / API-prefix rewriting | `frontend/next.config.ts`, `frontend/app/utils/appPaths.ts`, `frontend/app/FetchPrefix.tsx` |
| Edit Management / Settings UI tabs | Pick the panel in **Section 4** (`frontend/app/management/*.tsx`) |
| Edit user session context or feature-gate UI guard | `frontend/app/context/UserContext.tsx`, `frontend/app/components/RequireFeature.tsx` |

---

## 2. Backend Dashboard API Package (`backend/dashboard/routes/api/`)

All modules share `api_bp` mounted at `/api/dashboard` (registered via `api/__init__.py`). Every module is kept **≤ 500 lines**.

| Module | URL Prefixes / Endpoints | Responsibility |
|---|---|---|
| `api/__init__.py` | `api_bp` | Blueprint creation and submodule registration |
| `api/history_deep_dive.py` | `/history/*`, `/history_by_appr_num/*`, `/deep_dive/*` | SPL lineage, XML version diff, AI change summary, Deep Dive peers |
| `api/meddra.py` | `/meddra/scan_label/*`, `/meddra/profile/*`, `/meddra/search` | MedDRA scanning, label MedDRA profile, `enrich_faers_with_meddra()` |
| `api/faers.py` | `/faers/<drug_name>`, `/faers/trends`, `/faers/emerging`, `/faers/ai_*` | openFDA FAERS signals, trends, emerging AEs, AI rematch |
| `api/ai_examine.py` | `/ai_chat`, `/ai_search_help`, `/search_count`, `/ai_compare_summary`, `/examine/*` | Dashboard AI helpers and Examine prompt runner |
| `api/annotations_history.py` | `/save_annotation`, `/delete_annotation`, `/annotations/*`, `/query_history*` | Legacy & v2 label annotations, user query history |
| `api/favorites.py` | `/toggle_favorite*`, `/check_favorite*`, `/favorites_data`, `/update_favorite_tag`, `/favorite_all` | Favorite labels, comparison favorites, tagging, bulk favorite |
| `api/projects_labelings.py` | `/projects*`, `/create_task_from_query`, `/my_labelings` | Project CRUD, task-from-query builder, user label list |
| `api/ae_report_runner.py` | *(internal helpers)* | `run_ae_report_generation()`, `extract_ngram()`, `_faers_total()` |
| `api/ae_reports.py` | `/ae_report/*` | Project AE report CRUD, reanalyze, polling, JSON/Excel export |
| `api/toxicity.py` | `/dili/*`, `/dict/*`, `/diri/*`, `/pgx/*` | Shared `generic_assessment_route` / `run_assessment_logic` for organ tox & PGx |
| `api/pv_profile.py` | `/pv_profile/*`, `/labeling_ae/*` | PV profile generation, refresh, QC, feedback, LabelingAE highlights |
| `api/tasks_admin.py` | `/tasks/active`, `/tasks/<id>*`, `/admin/system-settings`, `/admin/oracle-*` | Task status/cancel and admin system/Oracle settings |

---

## 3. Feature Blueprints (`backend/`)

| Directory | Mounted Prefix | Core Entry File(s) |
|---|---|---|
| `backend/search/` | `/api/search`, `/api/mcp` | `blueprint.py`, `agent_loop.py`, `mcp_server.py`, `mcp_tools.py`, `mcp_advanced_tools.py`, `mcp_protocol_extras.py` |
| `backend/api_service/` | `/api/v1` | `blueprint.py` (RESTful labeling/section/PV API + `_extract_user_by_api_key`) |
| `backend/chemsearch/` | `/api/chemsearch` | `blueprint.py` (RDKit exact/substructure/similarity over Oracle or PG `unii_chem_struct`) |
| `backend/drugtox/` | `/api/drugtox` | `blueprint.py` (DILI/DICT/DIRI intelligence & market data) |
| `backend/labelcomp/` | `/api/labelcomp` | `blueprint.py` (cross-label & version comparison) |
| `backend/labelquery/` | `/api/labelquery` | `blueprint.py`, `oracle_compiler.py` (13-criteria query builder) |
| `backend/localquery/` | `/api/localquery` | `blueprint.py` (local PG query workspace) |
| `backend/device/` | `/api/device` | `blueprint.py`, `services/` (openFDA 510(k), PMA, recalls, MAUDE) |
| `backend/image_review/` & `dashboard/routes/image_analysis.py` | `/api/image-review`, `/api/image-analysis` | Visual review (`blueprint.py`) + active image proxy/read/process endpoints (`image_analysis.py`) |
| `backend/webtest/` | `/api/webtest` | `blueprint.py` (automated regression validation against FDA endpoints) |
| `backend/admin/tasks/` | *(Celery workers)* | `import_labels`, `import_meddra`, `import_drugtox`, `import_orangebook`, `generate_drugtox` |

---

## 4. Frontend App Router & Management Panels (`frontend/app/`)

### Top-level App Modules
| Route Directory | Purpose |
|---|---|
| `dashboard/` | Main workspace: results table, label viewer (`label/`), history (`history/`, `history_by_appr_num/`), AE reports (`ae-report/`), query history |
| `search/` | Label Copilot chat & DB-first discovery |
| `querybuilder/` *(shared components, no `page.tsx`)* | Shared criteria builder UI components used by `labelquery/` and `localquery/` |
| `labelquery/` & `localquery/` | Structured criteria query workspace (Oracle/general vs local PostgreSQL) |
| `admin_login/` *(alias: `admin-login/`)* | Admin login page (`admin-login/` is a URL-compatibility re-export shim) |
| `labelcomp/` | Side-by-side label comparison |
| `drugtox/` | Toxicology intelligence (`drugtox/[setId]`) |
| `chemsearch/` | Chemical structure search (SMILES / InChI / Ketcher) |
| `device/` | Medical device openFDA intelligence |
| `image-review/` | Labeling visual artwork & consistency review |
| `webtest/` | Automated FDA parity test dashboard |
| `tools/` & `platform/` | Central tool directory (`registry.ts`, `context.ts`, `ToolLauncher.tsx`) |
| `management/` | Settings, user management, API keys, MCP Playground, RBAC, DB maintenance |
| `wiki/` | In-app documentation viewer |

### Management Module (`frontend/app/management/`)
| File | Responsibility |
|---|---|
| `page.tsx` | Thin shell: auth/permission gate, sidebar nav, tab router, `usePersonalApiKey()` |
| `types.ts` | Shared interfaces (`User`, `AdminApiKey`, `OracleFormState`, `DbOverviewState`) + `formatUserDate()` |
| `usePersonalApiKey.ts` | Shared personal API key state & generate/revoke actions |
| `UserOverviewPanel.tsx` | Unified account overview for standard users & admins |
| `UsersManagementPanel.tsx` | User table, filters, sorting, pagination, create-user form |
| `ManageUserModal.tsx` | Two-column user detail modal (password, status, AI model, comments, admin API key) |
| `ApiKeyPanel.tsx` | Personal REST API key card + collapsible curl/Python examples |
| `McpPlaygroundPanel.tsx` | Interactive MCP v2.0 tester (Tools, Prompts, Resources) + client config generator |
| `TokenUsagePanel.tsx` | Admin & per-user LLM token usage analytics |
| `FeatureGatesPanel.tsx` | Product Toolbox (`mode='tools'`) & Function Control (`mode='functions'`) RBAC tables |
| `DatabaseManagementPanel.tsx` | Dataset sync table, chunked file uploads, task polling, update history |
| `OracleSettingsCard.tsx` | `useOracleSettings` hook, Oracle status bar, and DEV/TST preset configuration drawer |
| `DatabaseModals.tsx` | `TaskProgressBar`, `TaskLogModal`, `ConfirmDbUpdateModal`, `CompletedUpdateModal` |
| `AiPreferences.tsx` | Per-user AI provider & model configuration |

---

## 5. Database Scripts Index (`backend/database/scripts/`)

Organized by lifecycle (see `backend/database/scripts/README.md` for details):

### Active Initialization & Import Pipeline (Root)
| Script | Purpose |
|---|---|
| `pg_utils.py`, `spl_lineage.py` | Shared PostgreSQL helper and SPL version lineage SQL |
| `db_02_init_labeling_schema.py` | Creates `labeling` schema tables (`sum_spl`, `active_ingredients_map`, `epc_map`, `unii_chem_struct`, etc.) + `pg_trgm` GIN indexes |
| `db_03_init_public_schema.py` | Initializes `public` schema via SQLAlchemy `db.create_all()` |
| `db_04_import_orange_book.py` | Imports FDA Orange Book RLD/RS flags |
| `db_05_import_epc_indexing.py` | Imports FDA EPC pharmacologic class indexing |
| `db_06_create_admin.py` | Seeds initial admin user |
| `db_07_import_labels.py` | Bulk/monthly DailyMed SPL label import (`--force --skip-unpack`) |
| `db_08_import_archive_labels.py` | Archived SPL version sets import |
| `db_11_import_dili_reference.py` | Imports DILI Rule-of-Two reference set |
| `db_14_import_unii_structures.py` | Downloads FDA `UNII_Data.zip` and upserts SMILES into `labeling.unii_chem_struct` |

### Categorized Utility Subfolders
| Folder | Scripts |
|---|---|
| `maintenance/` | `db_09_update_columns.py`, `db_13_repair_spl_versions.py`, `sync_schema.py`, `pg_fix_identity.py`, `pg_import_csv.py` |
| `diagnostics/` | `check_schema.py`, `check_sum_spl_cols.py`, `list_tables_pg.py`, `debug_admin.py` |
| `legacy/` | `db_12_drop_fulltext_search.py`, `add_is_admin_column.py`, `update_user_schema.py`, `fix_favorite_columns.py`, `migrate_webtest_to_pg.py` |

### Other Operational Scripts
| Path | Purpose |
|---|---|
| `start_server.py`, `start_fdalabelv3.sh` | Main Docker Compose / Apptainer server orchestrator & SLURM wrapper |
| `backend/cron_webtest.py` | Scheduled WebTest cron runner (kept at `backend/` root for crontab compatibility) |
| `deploy/rapid_migration/` | RAPID package export/import and PostgreSQL dump/restore scripts |
| `frontend/scripts/` | `start-frontend.js`, `check-hardcoded-colors.js` |

---

## 6. AI Development Skills & Agent Rules of Thumb

- **Tool-Agnostic Skills (`.agents/skills/`):** Read [`.agents/skills/README.md`](../.agents/skills/README.md) and load the matching `SKILL.md` for recurring tasks (`add-backend-endpoint`, `add-frontend-tool`, `add-feature-gate`, `add-mcp-tool`, `add-db-change`, `verify-and-deploy`, `update_db`).

1. **500-Line Target:** Keep new or refactored modules/components under ~500 lines so an AI agent can read any unit in a single call.
2. **One Source of Truth per Concern:**
   - Agent instructions → `AGENTS.md` (with `CLAUDE.md` delegating to `@AGENTS.md`)
   - Tool catalog → `frontend/app/platform/registry.ts`
   - Feature gates → `backend/dashboard/services/feature_gates.py`
   - SPL XML retrieval → `FDALabelDBService.resolve_spl_xml()`
   - Runtime DB/Oracle config → `EnvService` (`backend/dashboard/services/env_service.py`)
3. **Update This Map:** Whenever you add a new blueprint, management panel, skill, or numbered DB script, add one row to this file.
