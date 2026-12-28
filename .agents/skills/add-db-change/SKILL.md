---
name: add-db-change
description: Safely add or modify PostgreSQL tables/columns across the dual-schema (public vs labeling) architecture, organize database scripts, and wire Celery background import tasks.
---

# Make a Database Schema or Import Pipeline Change

## 1. Dual-Schema Rule (`public` vs `labeling`)

AskFDALabel v5 uses **two PostgreSQL schemas** in one database:

| Schema | Created By | How to Modify |
|---|---|---|
| `public` | SQLAlchemy `db.create_all()` on startup (`backend/dashboard/__init__.py`) | Edit `backend/database/models.py`. For new columns on existing tables, ensure idempotent `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` or run `maintenance/sync_schema.py`. |
| `labeling` | Raw DDL in `backend/database/scripts/db_02_init_labeling_schema.py` | Update **both** `db_02_init_labeling_schema.py` (idempotent `CREATE TABLE/INDEX IF NOT EXISTS`) **and** the model in `backend/database/models.py` (`__table_args__ = {'schema': 'labeling'}`). |

**Remember:** Do not reintroduce DB full-text search (`spl_sections` / `TSVECTOR`); label bodies are read from disk via `sum_spl.local_path`.

## 2. Script Placement (`backend/database/scripts/`)

Follow the 4-category layout documented in `backend/database/scripts/README.md`:
- **Root (`backend/database/scripts/db_XX_*.py`):** Active numbered setup & recurring data imports.
- **`maintenance/`:** On-demand backfills, lineage repair, schema sync, bulk CSV tools.
- **`diagnostics/`:** Read-only inspection scripts.
- **`legacy/`:** Completed one-time historical migrations.

Every script must resolve `.env` from the **repo root** and add `backend/` (and `scripts/` for `pg_utils`) to `sys.path` so it works both on the host and inside `fdalabel-v3-backend`.

## 3. Long-Running Imports (`SystemTask` + Celery)

1. Put the worker function in `backend/admin/tasks/<task_name>.py` accepting `task_id` as its first argument.
2. Dispatch via `TaskService.create_task()` + `start_background_task()` (`execute_generic_task` imports by dotted module path from `backend/`).
3. Update task progress/status on the `SystemTask` row so the Management UI progress bar and log viewer work automatically.

## 4. Verification

```bash
# Syntax check
python3 -m py_compile backend/database/models.py <script_files>

# Verify startup schema drift check passes cleanly inside backend container
docker exec fdalabel-v3-backend python -c "
from app import create_unified_app
create_unified_app()
print('Schema drift check OK')
"

# Update docs
# Add new numbered scripts to backend/database/scripts/README.md and documents/AI_CODEBASE_MAP.md
```
