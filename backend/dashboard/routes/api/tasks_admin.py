"""Background task status/cancellation and admin system/Oracle settings routes."""
import os
import logging
import time
import threading
import signal
from flask import request, jsonify
from flask_login import login_required, current_user
from database import db, SystemTask
from dashboard.services.env_service import EnvService
from dashboard.services.fdalabel_db import FDALabelDBService
from . import api_bp

logger = logging.getLogger(__name__)


@api_bp.route('/tasks/active')
@login_required
def get_active_tasks():
    # Get all active SystemTasks for the current user
    active_tasks = SystemTask.query.filter(
        SystemTask.user_id == current_user.id,
        SystemTask.status.in_(['processing', 'pending'])
    ).order_by(SystemTask.created_at.desc()).all()
    
    return jsonify([{
        'id': t.id,
        'type': t.task_type,
        'status': t.status,
        'progress': t.progress,
        'message': t.message,
        'project_id': t.project_id,
        'project_title': t.project.title if t.project else None,
        'created_at': t.created_at.isoformat() + 'Z'
    } for t in active_tasks])


@api_bp.route('/tasks/<int:task_id>', methods=['GET'])
@login_required
def get_task_status(task_id):
    task = SystemTask.query.get_or_404(task_id)
    if task.user_id != current_user.id and (task.task_type in ('image_review', 'image_review_extract') or not current_user.is_admin):
        return jsonify({'success': False, 'error': 'Unauthorized'}), 403
    return jsonify({
        'success': True,
        'task': {
            'id': task.id,
            'type': task.task_type,
            'status': task.status,
            'progress': task.progress,
            'message': task.message,
            'error_details': task.error_details,
            'updated_at': task.updated_at.isoformat() + 'Z' if task.updated_at else None
        }
    })


@api_bp.route('/tasks/<int:task_id>/cancel', methods=['POST'])
@login_required
def cancel_task(task_id):
    task = SystemTask.query.get_or_404(task_id)
    if task.user_id != current_user.id and (task.task_type in ('image_review', 'image_review_extract') or not current_user.is_admin):
        return jsonify({'success': False, 'error': 'Unauthorized'}), 403
    if task.status in ['pending', 'processing']:
        task.status = 'cancelled'
        task.message = 'Cancelled by user.'
        db.session.commit()
        return jsonify({'success': True})
    return jsonify({'success': False, 'error': 'Task is not running'}), 400


@api_bp.route("/admin/system-settings", methods=["GET", "POST"])
@login_required
def admin_system_settings():
    if not current_user.is_admin:
        return jsonify({"success": False, "error": "Unauthorized"}), 403
        
    if request.method == "GET":
        config = EnvService.redact_config(EnvService.get_config())
        resp = jsonify({"success": True, "config": config})
        resp.headers["Cache-Control"] = "no-store"
        return resp
        
    if request.method == "POST":
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"success": False, "error": "Invalid JSON payload"}), 400
        
        old_config = EnvService.get_config()
        
        updated_config = EnvService.set_config(data)
        
        # If database environment or connection parameters changed, trigger reload
        db_changed = (
            old_config.get("postgres_db") != updated_config.get("postgres_db") or
            old_config.get("external_pg_host") != updated_config.get("external_pg_host") or
            old_config.get("external_pg_user") != updated_config.get("external_pg_user") or
            old_config.get("external_pg_password") != updated_config.get("external_pg_password") or
            old_config.get("external_pg_database") != updated_config.get("external_pg_database") or
            old_config.get("oracle_db_env") != updated_config.get("oracle_db_env") or
            old_config.get("labeling_source") != updated_config.get("labeling_source")
        )
        
        if db_changed:
            # Immediately clear the in-process DB connection cache so the new
            # labeling_source setting takes effect without waiting for Gunicorn reload
            from dashboard.services.fdalabel_db import FDALabelDBService
            FDALabelDBService.reset_cache()

            # We trigger a reload on a separate thread so we can return the success response first
            def reload_gunicorn():
                import time
                time.sleep(1)
                try:
                    os.kill(os.getppid(), signal.SIGHUP)
                except Exception as e:
                    logger.error(f"Failed to send SIGHUP to Gunicorn: {e}")
            
            threading.Thread(target=reload_gunicorn).start()
            
        return jsonify({"success": True, "message": "Settings updated"})


@api_bp.route("/admin/oracle-settings", methods=["GET", "POST"])
@login_required
def admin_oracle_settings():
    """
    Reads/writes the FDALabel Oracle connection, which SPL resolution falls
    back to when a labeling has no local file. See
    FDALabelDBService.resolve_spl_xml.

    GET also returns the DEV and TST presets straight from .env so the panel's
    quick buttons can fill the form without a second round trip. The password is
    returned in full — the panel masks it by default and lets the admin unhide
    it — so the route is admin-only.
    """
    if not current_user.is_admin:
        return jsonify({"success": False, "error": "Unauthorized"}), 403

    from dashboard.services.fdalabel_db import FDALabelDBService

    if request.method == "GET":
        target = FDALabelDBService.resolve_oracle_target()
        env_user, env_password = FDALabelDBService.get_oracle_env_credentials()
        resp = jsonify({
            "success": True,
            "settings": target,
            "presets": {
                "dev": {**FDALabelDBService.get_oracle_env_preset("dev"), "user": env_user, "password": env_password},
                "tst": {**FDALabelDBService.get_oracle_env_preset("tst"), "user": env_user, "password": env_password},
            },
        })
        resp.headers["Cache-Control"] = "no-store"
        return resp

    data = request.json or {}
    oracle_env = data.get("oracle_db_env")
    payload = {
        "oracle_host": (data.get("host") or "").strip(),
        "oracle_port": str(data.get("port") or "").strip(),
        "oracle_service": (data.get("service") or "").strip(),
        "oracle_user": (data.get("user") or "").strip(),
        "oracle_password": data.get("password") or "",
    }
    if oracle_env in ("dev", "tst"):
        payload["oracle_db_env"] = oracle_env

    if payload["oracle_port"]:
        try:
            int(payload["oracle_port"])
        except ValueError:
            return jsonify({"success": False, "error": f"Port must be a number (got '{payload['oracle_port']}')."}), 400

    EnvService.set_config(payload)
    # Drop the pool so the very next Oracle query dials the new target.
    FDALabelDBService.reset_oracle_pool()

    resp = jsonify({"success": True, "settings": FDALabelDBService.resolve_oracle_target()})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@api_bp.route("/admin/oracle-test", methods=["POST"])
@login_required
def admin_oracle_test():
    """Probes an Oracle target with `SELECT 1 FROM DUAL` without saving it."""
    if not current_user.is_admin:
        return jsonify({"success": False, "error": "Unauthorized"}), 403

    from dashboard.services.fdalabel_db import FDALabelDBService

    data = request.json or {}
    saved = FDALabelDBService.resolve_oracle_target()
    ok, message, elapsed_ms = FDALabelDBService.test_oracle_connection(
        host=data.get("host") if data.get("host") is not None else saved["host"],
        port=data.get("port") if data.get("port") is not None else saved["port"],
        service=data.get("service") if data.get("service") is not None else saved["service"],
        user=data.get("user") if data.get("user") is not None else saved["user"],
        password=data.get("password") if data.get("password") is not None else saved["password"],
    )
    return jsonify({"success": ok, "message": message, "elapsed_ms": elapsed_ms})
