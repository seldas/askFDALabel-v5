"""Pharmacovigilance (PV) profile CRUD, QC, feedback, and LabelingAE routes."""
import json
import os
import requests
import logging
from flask import request, jsonify
from flask_login import current_user
from dashboard.config import Config
from . import api_bp

logger = logging.getLogger(__name__)


@api_bp.route('/pv_profile/<set_id>', methods=['GET', 'POST'])
def get_pv_profile(set_id):
    """
    Returns the PV-Profile (Pharmacovigilance / Adverse Event Heatmap)
    for a single drug label (PLR, Non-PLR, or OTC).
    """
    from dashboard.services.pv_profile_service import PVProfileService
    from flask_login import current_user

    spl_id = request.args.get('spl_id')
    auto_generate = request.args.get('generate', '0').lower() in ('1', 'true') or request.method == 'POST'
    force_refresh = request.args.get('refresh', '0').lower() in ('1', 'true')
    user = current_user if current_user.is_authenticated else None

    try:
        result = PVProfileService.get_or_generate_profile(
            set_id=set_id,
            spl_id=spl_id,
            force_refresh=force_refresh,
            auto_generate=auto_generate,
            user=user
        )

        if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], int):
            return jsonify(result[0]), result[1]

        return jsonify(result)
    except Exception as e:
        logger.exception(f"Error generating PV-Profile for {set_id}: {e}")
        return jsonify({'error': str(e)}), 500


@api_bp.route('/pv_profile/<set_id>/refresh', methods=['POST'])
def refresh_pv_profile(set_id):
    """
    Forces re-extraction of the PV-Profile via AI and updates the database cache.
    """
    from dashboard.services.pv_profile_service import PVProfileService
    from flask_login import current_user

    spl_id = request.args.get('spl_id')
    user = current_user if current_user.is_authenticated else None

    try:
        result = PVProfileService.get_or_generate_profile(
            set_id=set_id,
            spl_id=spl_id,
            force_refresh=True,
            user=user
        )
        if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], int):
            return jsonify(result[0]), result[1]

        return jsonify(result)
    except Exception as e:
        logger.exception(f"Error refreshing PV-Profile for {set_id}: {e}")
        return jsonify({'error': str(e)}), 500


@api_bp.route('/pv_profile/<set_id>/feedback', methods=['GET', 'POST'])
def handle_pv_profile_feedback(set_id):
    """
    Handles user feedback for adverse events and leftover terms:
    - POST: records or toggles a feedback tag ('is_ae' or 'not_ae')
    - GET: returns all recorded feedback tags for the given set_id
    """
    from dashboard.services.pv_profile_service import PVProfileService
    from flask_login import current_user

    user = current_user if current_user.is_authenticated else None

    if request.method == 'GET':
        feedbacks = PVProfileService.get_feedbacks(set_id)
        return jsonify({'set_id': set_id, 'feedbacks': feedbacks})

    data = request.get_json(silent=True) or {}
    term = data.get('term')
    feedback_type = data.get('feedback_type') # 'is_ae' or 'not_ae'
    spl_id = data.get('spl_id')
    meddra_pt = data.get('meddra_pt')
    soc_name = data.get('soc_name')
    section_name = data.get('section_name')
    comment = data.get('comment')

    if not term or not feedback_type:
        return jsonify({'error': 'term and feedback_type are required'}), 400

    result = PVProfileService.record_feedback(
        set_id=set_id,
        term=term,
        feedback_type=feedback_type,
        spl_id=spl_id,
        meddra_pt=meddra_pt,
        soc_name=soc_name,
        section_name=section_name,
        comment=comment,
        user=user
    )

    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], int):
        return jsonify(result[0]), result[1]

    return jsonify(result)


@api_bp.route('/pv_profile/<set_id>/update_with_tags', methods=['POST'])
def update_pv_profile_with_tags(set_id):
    """
    Admin/Developer endpoint: incorporates reviewer-approved tagged terms into the PV Profile,
    finding original label quotes and standardizing them with a [Manual Adjusted] badge.
    """
    from dashboard.services.pv_profile_service import PVProfileService
    from flask_login import current_user

    user = current_user if current_user.is_authenticated else None
    data = request.get_json(silent=True) or {}
    approved_terms = data.get('approved_terms') # list of approved term strings (or None for all)
    spl_id = data.get('spl_id')

    try:
        result = PVProfileService.update_profile_with_tags(
            set_id=set_id,
            approved_terms=approved_terms,
            spl_id=spl_id,
            user=user
        )
        if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], int):
            return jsonify(result[0]), result[1]

        return jsonify(result)
    except Exception as e:
        logger.exception(f"Error updating PV Profile with tags for {set_id}: {e}")
        return jsonify({'error': str(e)}), 500


@api_bp.route('/pv_profile/<set_id>/qc', methods=['POST'])
def run_pv_profile_qc(set_id):
    """
    Executes the dual-agent QC workflow (Term Accuracy QC & Citation Verification QC)
    for a given drug's PV Profile, persists the audit report and flags in DB,
    and returns the updated profile data.
    """
    from dashboard.services.pv_profile_qc_service import PVProfileQCService
    from flask_login import current_user

    spl_id = request.args.get('spl_id')
    user = current_user if current_user.is_authenticated else None

    try:
        result = PVProfileQCService.run_qc(
            set_id=set_id,
            spl_id=spl_id,
            user=user
        )
        if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], int):
            return jsonify(result[0]), result[1]

        return jsonify(result)
    except Exception as e:
        logger.exception(f"Error running PV-Profile QC for {set_id}: {e}")
        return jsonify({'error': str(e)}), 500


@api_bp.route('/labeling_ae/<set_id>', methods=['GET'])
def get_labeling_ae_annotations(set_id):
    """
    Fetch external safety annotations for a given set_id from the LabelingAE server.
    Configured via LABELING_AE_SERVER in .env (default: http://ncslphpcgpu02:8809).
    Target: {LABELING_AE_SERVER}/v1/safety/labels/{set_id}/annotations
    """
    from dashboard.services.deployment import is_rapid
    if is_rapid():
        return jsonify({
            'status': 'unreachable',
            'error': 'Labeling AE (Beta) is disabled in RAPID because its HPC annotation service is not accessible from this environment.',
        }), 503
    example_path = os.path.join(str(Config.PROJECT_ROOT), 'deploy', 'data_transfer', 'example.labelingAE.json')
    if set_id == 'example' and os.path.exists(example_path):
        try:
            with open(example_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return jsonify({
                'status': 'success',
                'set_id': set_id,
                'server': 'Local Example (deploy/data_transfer/example.labelingAE.json)',
                'target_url': example_path,
                'data': data
            })
        except Exception as e:
            logger.warning(f"Failed to read example labelingAE json: {e}")

    server_base = getattr(Config, 'LABELING_AE_SERVER', 'http://ncslphpcgpu02:8809').rstrip('/')
    target_url = f"{server_base}/v1/safety/labels/{set_id}/annotations"
    try:
        resp = requests.get(target_url, timeout=12)
        if resp.status_code == 200:
            try:
                data = resp.json()
                return jsonify({
                    'status': 'success',
                    'set_id': set_id,
                    'server': server_base,
                    'target_url': target_url,
                    'data': data
                })
            except Exception:
                return jsonify({
                    'status': 'error',
                    'set_id': set_id,
                    'server': server_base,
                    'target_url': target_url,
                    'error': 'Upstream response was not valid JSON',
                    'raw_text': resp.text[:1000]
                }), 502
        elif resp.status_code == 404:
            return jsonify({
                'status': 'not_found',
                'set_id': set_id,
                'server': server_base,
                'target_url': target_url,
                'error': f'No annotations found for set_id {set_id} on LabelingAE server'
            }), 404
        else:
            return jsonify({
                'status': 'error',
                'set_id': set_id,
                'server': server_base,
                'target_url': target_url,
                'error': f'Upstream server returned HTTP {resp.status_code}',
                'upstream_status': resp.status_code
            }), resp.status_code
    except requests.exceptions.RequestException as e:
        logger.warning(f"Failed to connect to LabelingAE server at {target_url}: {e}")
        if set_id == 'fc8e868f-9699-4ae6-83d5-fa27789336cd' and os.path.exists(example_path):
            try:
                with open(example_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                return jsonify({
                    'status': 'success',
                    'set_id': set_id,
                    'server': f"{server_base} (offline fallback: example.labelingAE.json)",
                    'target_url': target_url,
                    'data': data
                })
            except Exception:
                pass
        return jsonify({
            'status': 'unreachable',
            'set_id': set_id,
            'server': server_base,
            'target_url': target_url,
            'error': f'Could not connect to LabelingAE server ({server_base}): {str(e)}'
        }), 502
