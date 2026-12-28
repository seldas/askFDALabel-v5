import os
from flask import Flask
from dotenv import load_dotenv

from pathlib import Path
from dashboard.config import Config
from database import db, migrate, login_manager, User, Project, Favorite, FavoriteComparison, MeddraSOC, ExaminePrompt

def create_app(config_class=Config):
    env_path = Path(__file__).resolve().parent.parent.parent / '.env'
    load_dotenv(dotenv_path=env_path)
    
    app = Flask(__name__)
    app.config.from_object(config_class)
    app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0

    # Initialize Extensions
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"

    # Register Blueprints
    from dashboard.routes.auth import auth_bp
    from dashboard.routes.main import main_bp
    from dashboard.routes.api import api_bp
    from dashboard.routes.admin import admin_bp
    from dashboard.routes.ro2 import ro2_bp

    app.register_blueprint(auth_bp, url_prefix='/api/dashboard/auth')
    from dashboard.routes.saml import saml_bp, acs
    app.register_blueprint(saml_bp, url_prefix='/api/dashboard/auth/saml')
    acs_path = os.getenv('SAML_ACS_PATH', '/api/dashboard/auth/saml/acs')
    if not acs_path.startswith('/') or '?' in acs_path or '<' in acs_path:
        raise ValueError('SAML_ACS_PATH must be a fixed backend route path')
    app.add_url_rule(acs_path, 'saml.acs', acs, methods=['POST'])
    app.register_blueprint(main_bp, url_prefix='/api/dashboard')
    app.register_blueprint(api_bp, url_prefix='/api/dashboard')
    app.register_blueprint(admin_bp, url_prefix='/api/dashboard/admin')
    app.register_blueprint(ro2_bp, url_prefix='/api/dashboard/ro2')

    # Ensure data directories exist
    os.makedirs(app.config["DATA_DIR"], exist_ok=True)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    if app.config.get("SPL_CACHE_DIR"):
        os.makedirs(app.config["SPL_CACHE_DIR"], exist_ok=True)

    @login_manager.user_loader
    def load_user(user_id):
        user = User.query.get(int(user_id))
        if user and hasattr(user, 'is_active') and getattr(user, 'is_active') is False:
            return None
        return user

    with app.app_context():
        # Ensure pgvector extension exists before creating tables
        if "postgresql" in app.config.get("SQLALCHEMY_DATABASE_URI", ""):
            import time
            from sqlalchemy.exc import OperationalError
            from sqlalchemy import text
            
            max_retries = 10
            retry_interval = 3
            for attempt in range(1, max_retries + 1):
                try:
                    db.session.execute(text("SELECT 1"))
                    db.session.commit()
                    break
                except OperationalError as e:
                    print(f"Database connection attempt {attempt}/{max_retries} failed (DB starting up?): {e}")
                    db.session.rollback()
                    if attempt == max_retries:
                        raise e
                    time.sleep(retry_interval)

            try:
                db.session.execute(text("CREATE SCHEMA IF NOT EXISTS labeling"))
                db.session.commit()
            except Exception as e:
                print(f"Error initializing labeling schema: {e}")
                db.session.rollback()
        ensure_user_pk()
        db.create_all()
        ensure_user_schema()
        migrate_projects()
        seed_examine_prompts()
        seed_feature_gate_rows()
        check_meddra_data()

        from database.schema_check import check_schema_drift
        check_schema_drift(db)

    return app

def ensure_user_pk():
    """Ensure user table has a PRIMARY KEY or UNIQUE constraint on id before create_all runs."""
    try:
        from sqlalchemy import text
        dialect = db.engine.dialect.name
        if dialect == 'postgresql':
            exists = db.session.execute(text("""
                SELECT EXISTS (
                    SELECT 1 FROM information_schema.tables 
                    WHERE table_schema = current_schema() AND table_name = 'user'
                );
            """)).scalar()
            if not exists:
                return

            has_pk_or_uniq = db.session.execute(text("""
                SELECT c.conname
                FROM pg_constraint c
                JOIN pg_class t ON c.conrelid = t.oid
                JOIN pg_namespace n ON t.relnamespace = n.oid
                JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(c.conkey)
                WHERE n.nspname = current_schema()
                  AND t.relname = 'user'
                  AND c.contype IN ('p', 'u')
                  AND a.attname = 'id';
            """)).fetchone()

            if not has_pk_or_uniq:
                print("[User] 'user' table is missing PRIMARY KEY or UNIQUE constraint on 'id'. Adding it now...")
                db.session.execute(text('ALTER TABLE "user" ALTER COLUMN id SET NOT NULL;'))
                has_pk = db.session.execute(text("""
                    SELECT c.conname
                    FROM pg_constraint c
                    JOIN pg_class t ON c.conrelid = t.oid
                    JOIN pg_namespace n ON t.relnamespace = n.oid
                    WHERE n.nspname = current_schema()
                      AND t.relname = 'user'
                      AND c.contype = 'p';
                """)).scalar()
                if not has_pk:
                    db.session.execute(text('ALTER TABLE "user" ADD CONSTRAINT user_pkey PRIMARY KEY (id);'))
                else:
                    db.session.execute(text('ALTER TABLE "user" ADD CONSTRAINT user_id_key UNIQUE (id);'))
                db.session.commit()
                print("[User] Successfully repaired 'user' table constraint on 'id'.")
    except Exception as e:
        print(f"[User] Note ensuring user pk constraint: {e}")
        db.session.rollback()

def ensure_user_schema():
    """Ensure user table columns are up to date and username is lowercase varchar."""
    try:
        from sqlalchemy import text
        dialect = db.engine.dialect.name
        if dialect == 'postgresql':
            type_sql = text("""
                SELECT udt_name 
                FROM information_schema.columns 
                WHERE table_name='user' 
                  AND column_name='username' 
                  AND table_schema = current_schema();
            """)
            type_res = db.session.execute(type_sql).fetchone()
            if type_res and type_res[0].lower() == 'citext':
                print("Migrating 'username' column in 'user' table from 'citext' to 'varchar(100)'...")
                alter_type_sql = text('ALTER TABLE "user" ALTER COLUMN username TYPE VARCHAR(100);')
                db.session.execute(alter_type_sql)
                db.session.commit()
                print("'username' column successfully altered to 'varchar(100)'.")

            # Ensure all existing usernames are lowercased
            db.session.execute(text('UPDATE "user" SET username = LOWER(username);'))
            db.session.commit()

            # `role` postdates the table, and db.create_all() only creates
            # missing tables -- it never adds a column to one that exists. Add
            # it here and backfill from is_admin so an upgraded deployment
            # authorizes correctly on first boot.
            db.session.execute(text(
                'ALTER TABLE "user" ADD COLUMN IF NOT EXISTS role VARCHAR(20) '
                "NOT NULL DEFAULT 'user';"
            ))
            db.session.execute(text(
                'ALTER TABLE "user" ADD COLUMN IF NOT EXISTS can_comment BOOLEAN NOT NULL DEFAULT TRUE;'
            ))
            db.session.execute(text(
                'ALTER TABLE "user" ADD COLUMN IF NOT EXISTS api_key VARCHAR(64);'
            ))
            # Existing admins keep admin; everyone else lands on 'user', so no
            # account silently gains database selection during the upgrade.
            # Guarded on the default value: this must not overwrite a role an
            # admin has since assigned.
            db.session.execute(text(
                "UPDATE \"user\" SET role = 'admin' WHERE is_admin IS TRUE AND role = 'user';"
            ))
            db.session.execute(text(
                'ALTER TABLE "user" ADD COLUMN IF NOT EXISTS created_at TIMESTAMP WITHOUT TIME ZONE;'
            ))
            db.session.execute(text(
                'ALTER TABLE "user" ADD COLUMN IF NOT EXISTS last_login TIMESTAMP WITHOUT TIME ZONE;'
            ))
            db.session.execute(text(
                "UPDATE \"user\" SET created_at = '2026-01-01 00:00:00' WHERE created_at IS NULL;"
            ))
            db.session.execute(text(
                'ALTER TABLE "user" ADD COLUMN IF NOT EXISTS api_key_created_at TIMESTAMP WITHOUT TIME ZONE;'
            ))
            db.session.execute(text(
                'ALTER TABLE "user" ADD COLUMN IF NOT EXISTS api_key_last_used TIMESTAMP WITHOUT TIME ZONE;'
            ))
            db.session.execute(text(
                "UPDATE \"user\" SET api_key_created_at = '2026-01-01 00:00:00' WHERE api_key IS NOT NULL AND api_key_created_at IS NULL;"
            ))
            db.session.commit()
    except Exception as e:
        print(f"Schema check error (user): {e}")
        db.session.rollback()

def seed_feature_gate_rows():
    """Inserts a row for any gated feature that does not have one yet."""
    try:
        from dashboard.services.feature_gates import seed_feature_gates
        seed_feature_gates()
    except Exception as e:
        print(f"Feature gate seeding error: {e}")


def check_meddra_data():
    """Checks if MedDRA tables are populated and warns the user if not."""
    try:
        from database import MeddraSOC
        count = MeddraSOC.query.count()
        if count == 0:
            print("\n" + "!"*60)
            print("WARNING: MedDRA dictionary data is not populated in the database.")
            print("FAERS analysis features will have limited details (N/A for SOC/HLT).")
            print("To fix this, upload meddra.zip and run the MedDRA import from:")
            print("    System Management -> Database Maintenance (backend/admin/tasks/import_meddra.py)")
            print("!"*60 + "\n")
    except Exception as e:
        # Tables might not exist yet if migration hasn't run
        pass

def seed_examine_prompts():
    """Auto-populate the examine_prompts table with default clinical query templates.
    Runs on every startup; upserts built-in prompts by title so changes propagate to existing DBs."""
    try:
        # Deduplicate: for each title keep only the lowest-id row, delete the rest
        all_prompts = ExaminePrompt.query.order_by(ExaminePrompt.id).all()
        seen_titles = set()
        for p in all_prompts:
            if p.title in seen_titles:
                db.session.delete(p)
            else:
                seen_titles.add(p.title)
        db.session.commit()

        defaults = [
            {
                'title': 'Maximum Daily Dose (MDD)',
                'description': 'Identifies the maximum daily dose, dosing ceiling, and any indication-specific caps stated in the labeling.',
                'prompt_text': (
                    "You are a clinical pharmacology expert reviewing an FDA-approved drug labeling document. "
                    "Your task is to identify and clearly state the Maximum Daily Dose (MDD) for this drug.\n\n"
                    "Instructions:\n"
                    "1. Scan Section 2 (Dosage and Administration) and Section 10 (Overdosage) of the label.\n"
                    "2. State the absolute maximum daily dose with units (e.g., mg/day, mcg/day).\n"
                    "3. If different indications have different maximum doses, list each separately with its indication.\n"
                    "4. If maximum dose varies by patient population (e.g., pediatric, renal impairment), note each.\n"
                    "5. End your answer with a verbatim quote from the label that directly states the maximum dose limit. "
                    "Format it as: **Verbatim:** \"[exact quote here]\"\n\n"
                    "IMPORTANT — Tag every MDD value: whenever you state a Maximum Daily Dose number (dose + unit), "
                    "wrap it in <MDD> tags so it can be highlighted in the UI. "
                    "Example: The maximum daily dose is <MDD>400 mg/day</MDD>. "
                    "Apply this tag to every distinct MDD value you report, including population-specific ones.\n\n"
                    "Be concise, use clinical formatting. Do not invent data not present in the label."
                ),
                'display_order': 1,
            },
            {
                'title': 'Boxed Warnings & Contraindications',
                'description': 'Extracts all boxed warnings, contraindications, and the clinical rationale behind each.',
                'prompt_text': (
                    "You are a clinical pharmacology expert reviewing an FDA-approved drug labeling document. "
                    "Your task is to extract and summarize the drug's safety profile from its most critical sections.\n\n"
                    "Instructions:\n"
                    "1. List all Boxed Warning items verbatim (Section 5 / Highlights), if any.\n"
                    "2. List all Contraindications (Section 4) as a bulleted list.\n"
                    "3. For each contraindication, briefly state the clinical rationale (why it is contraindicated).\n"
                    "4. Note any patient populations specifically mentioned as contraindicated.\n\n"
                    "Use markdown formatting: bold warning titles, bullet points for each item. Be concise and factual."
                ),
                'display_order': 2,
            },
            {
                'title': 'Special Population Dose Adjustments',
                'description': 'Summarizes dosing adjustments for renal/hepatic impairment, pregnancy, pediatric, and geriatric populations.',
                'prompt_text': (
                    "You are a clinical pharmacology expert reviewing an FDA-approved drug labeling document. "
                    "Your task is to summarize all dose adjustment recommendations for special populations.\n\n"
                    "Instructions:\n"
                    "Scan Section 2 (Dosage and Administration) and Section 8 (Use in Specific Populations). "
                    "For each of the following populations, state whether dose adjustment is required, recommended, or not applicable. "
                    "If adjustment is required, state the specific recommendation:\n"
                    "- Renal Impairment (mild/moderate/severe, ESRD)\n"
                    "- Hepatic Impairment (Child-Pugh A/B/C)\n"
                    "- Pediatric Use\n"
                    "- Geriatric Use\n"
                    "- Pregnancy & Lactation\n\n"
                    "Format as a structured table if possible. State 'Not addressed in labeling' if information is absent."
                ),
                'display_order': 3,
            },
            {
                'title': 'Drug Interactions & CYP Metabolism',
                'description': 'Identifies major drug-drug interactions and the CYP enzyme profile for this drug.',
                'prompt_text': (
                    "You are a clinical pharmacology expert reviewing an FDA-approved drug labeling document. "
                    "Your task is to summarize the drug interaction profile.\n\n"
                    "Instructions:\n"
                    "1. State the primary CYP enzymes responsible for metabolism of this drug (substrate, inducer, or inhibitor).\n"
                    "2. List major drug-drug interactions from Section 7 (Drug Interactions), categorized as:\n"
                    "   - **Contraindicated combinations** (do not use together)\n"
                    "   - **Requires dose adjustment or monitoring**\n"
                    "   - **Informational** (use with caution)\n"
                    "3. Mention any significant food/beverage interactions (e.g., grapefruit juice).\n\n"
                    "Be specific. Include drug names and the mechanism of interaction where stated in the label."
                ),
                'display_order': 4,
            },
        ]
        inserted = updated = 0
        for p in defaults:
            existing = ExaminePrompt.query.filter_by(title=p['title']).first()
            if existing:
                existing.description  = p['description']
                existing.prompt_text  = p['prompt_text']
                existing.display_order = p['display_order']
                updated += 1
            else:
                db.session.add(ExaminePrompt(**p))
                inserted += 1
        db.session.commit()
        print(f"[Examine] Examine prompts: {inserted} inserted, {updated} updated.")
    except Exception as e:
        print(f"[Examine] Failed to seed prompts: {e}")
        db.session.rollback()


def migrate_projects():
    """Ensure all users have a 'Favorite' Project and move orphaned items there."""
    try:
        favorite_owners = {
            row[0]
            for row in db.session.query(Project.owner_id).filter(Project.title == "Favorite").all()
        }

        # 1. Rename old "Default Project" or "Not Grouped" if user doesn't already have "Favorite"
        old_defaults = Project.query.filter(
            Project.title.in_(["Default Project", "Not Grouped"])
        ).all()
        renamed = False
        for proj in old_defaults:
            if proj.owner_id not in favorite_owners:
                proj.title = "Favorite"
                if proj.display_order is None:
                    proj.display_order = 0
                favorite_owners.add(proj.owner_id)
                renamed = True

        # 2. Batch-create "Favorite" project for any users still missing one
        if favorite_owners:
            missing_user_ids = [
                row[0] for row in db.session.query(User.id).filter(~User.id.in_(favorite_owners)).all()
            ]
        else:
            missing_user_ids = [row[0] for row in db.session.query(User.id).all()]

        for uid in missing_user_ids:
            db.session.add(Project(title="Favorite", description="My favorite drug labels", owner_id=uid, display_order=0))

        if renamed or missing_user_ids:
            db.session.flush()

        # 3. Batch-assign any orphaned Favorites and Comparisons to the user's "Favorite" project
        orphaned_favs = Favorite.query.filter(Favorite.project_id.is_(None)).all()
        orphaned_comps = FavoriteComparison.query.filter(FavoriteComparison.project_id.is_(None)).all()
        if orphaned_favs or orphaned_comps:
            fav_proj_map = dict(
                db.session.query(Project.owner_id, Project.id)
                .filter(Project.title == "Favorite")
                .all()
            )
            for fav in orphaned_favs:
                if fav.user_id in fav_proj_map:
                    fav.project_id = fav_proj_map[fav.user_id]
            for comp in orphaned_comps:
                if comp.user_id in fav_proj_map:
                    comp.project_id = fav_proj_map[comp.user_id]

        if renamed or missing_user_ids or orphaned_favs or orphaned_comps:
            db.session.commit()
    except Exception as e:
        print(f"Migration error: {e}")
        db.session.rollback()
