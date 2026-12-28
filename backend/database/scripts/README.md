# Database Scripts Catalog (`backend/database/scripts/`)

Scripts are organized into 4 categories by operational lifecycle. All scripts run from the repo root (or inside `fdalabel-v3-backend` with `PYTHONPATH=.`).

## 1. Active Initialization & Import Pipeline (Root Directory)

Kept at the root of `backend/database/scripts/` because Celery tasks (`backend/admin/tasks/`), `.agents/skills/update_db/`, and deployment runbooks invoke them directly.

| Script | Role |
|---|---|
| `pg_utils.py` | Shared PostgreSQL connection & bulk-insert helper |
| `spl_lineage.py` | Shared SPL version parsing & `is_latest` lineage SQL |
| `db_02_init_labeling_schema.py` | Creates `labeling` schema tables (`sum_spl`, `epc_map`, `unii_chem_struct`, etc.) + `pg_trgm` indexes |
| `db_03_init_public_schema.py` | Creates `public` schema tables via SQLAlchemy `db.create_all()` |
| `db_04_import_orange_book.py` | Imports FDA Orange Book RLD / RS flags |
| `db_05_import_epc_indexing.py` | Imports FDA EPC pharmacologic class indexing |
| `db_06_create_admin.py` | Seeds initial admin user |
| `db_07_import_labels.py` | DailyMed SPL bulk / monthly incremental import (`--force --skip-unpack`) |
| `db_08_import_archive_labels.py` | Imports archived SPL label sets |
| `db_11_import_dili_reference.py` | Imports DILI Rule-of-Two reference dataset |
| `db_14_import_unii_structures.py` | Downloads FDA `UNII_Data.zip` and upserts SMILES into `labeling.unii_chem_struct` |

## 2. Maintenance & Repair (`maintenance/`)

On-demand operator utilities for backfills, lineage repair, schema synchronization, and bulk CSV loads.

| Script | Purpose |
|---|---|
| `maintenance/db_09_update_columns.py` | Fast parallel metadata backfill on `labeling.sum_spl` & `active_ingredients_map` |
| `maintenance/db_13_repair_spl_versions.py` | Audits & repairs same-day SPL version `is_latest` lineage |
| `maintenance/sync_schema.py` | Syncs SQLAlchemy model columns into PostgreSQL |
| `maintenance/pg_fix_identity.py` | Repairs PostgreSQL `id` identity/sequence columns after restores |
| `maintenance/pg_import_csv.py` | Generic CSV-to-PostgreSQL bulk importer |

## 3. Read-Only Diagnostics (`diagnostics/`)

Safe inspection and troubleshooting scripts (no writes).

| Script | Purpose |
|---|---|
| `diagnostics/check_schema.py` | Prints total label count in `labeling.sum_spl` |
| `diagnostics/check_sum_spl_cols.py` | Lists all columns on `labeling.sum_spl` |
| `diagnostics/list_tables_pg.py` | Lists all PostgreSQL schemas and base tables |
| `diagnostics/debug_admin.py` | Verifies admin user row, `is_admin` column, and password check |

## 4. Historical / One-Off Migrations (`legacy/`)

Completed one-time migrations kept only for audit or upgrading very old database snapshots.

| Script | Purpose |
|---|---|
| `legacy/db_12_drop_fulltext_search.py` | One-way migration removing legacy `spl_sections` TSVECTOR & `label_embeddings` |
| `legacy/add_is_admin_column.py` | Early patch adding `user.is_admin` |
| `legacy/update_user_schema.py` | Early patch adding `role`, `api_key`, `is_active` to `user` |
| `legacy/fix_favorite_columns.py` | Early patch widening `favorite.*` columns to `TEXT` |
| `legacy/migrate_webtest_to_pg.py` | One-off migration from legacy Excel/JSON WebTest files into PostgreSQL |
