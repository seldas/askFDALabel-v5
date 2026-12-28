"""Label annotations (legacy & v2) and per-user query history routes."""
import json
import logging
from flask import request, jsonify
from flask_login import login_required, current_user
from sqlalchemy import or_
from database import (
    db,
    Project,
    Annotation,
    LabelAnnotation,
    UserQueryHistory,
    utc_now,
)
from dashboard.routes.guards import require_feature
from . import api_bp

logger = logging.getLogger(__name__)


@api_bp.route('/save_annotation', methods=['POST'])
@login_required
def save_annotation():
    if not getattr(current_user, 'can_comment', True):
        return jsonify({'error': 'Saving AI notes has been disabled for your account by an administrator.'}), 403
    data = request.get_json()
    set_id = data.get('set_id')
    section_num = data.get('section_number', 'TOP') 
    question = data.get('question')
    answer = data.get('answer')
    keywords = data.get('keywords', [])
    is_public = data.get('is_public', False)
    
    if not set_id:
        return jsonify({'error': 'Missing set_id'}), 400
    
    if not question or not answer:
        return jsonify({'error': 'Missing question or answer'}), 400
        
    new_annotation = Annotation(
        user_id=current_user.id,
        set_id=set_id,
        section_number=str(section_num) if section_num else 'TOP',
        question=question,
        answer=answer,
        keywords=json.dumps(keywords),
        is_public=is_public
    )
    
    db.session.add(new_annotation)
    db.session.commit()
    
    return jsonify({'success': True, 'id': str(new_annotation.id)})


@api_bp.route('/delete_annotation', methods=['POST'])
@login_required
def delete_annotation():
    data = request.get_json()
    annotation_id = data.get('id')
    
    if not annotation_id:
        return jsonify({'error': 'Missing id'}), 400
        
    annotation = Annotation.query.filter_by(id=int(annotation_id), user_id=current_user.id).first()
    
    if annotation:
        db.session.delete(annotation)
        db.session.commit()
        return jsonify({'success': True})
        
    return jsonify({'error': 'Annotation not found or permission denied'}), 404


@api_bp.route('/annotations/save', methods=['POST'])
@login_required
def save_label_annotation():
    if not getattr(current_user, 'can_comment', True):
        return jsonify({'error': 'Highlights and annotations have been disabled for your account by an administrator.'}), 403
    data = request.get_json(silent=True) or {}

    raw_project_id = data.get('project_id', None)
    project_id = None
    if raw_project_id not in (None, '', 'null'):
        try:
            project_id = int(raw_project_id)
        except (TypeError, ValueError):
            return jsonify({'error': 'Invalid project_id'}), 400

    set_id = data.get('set_id')
    section_id = data.get('section_id')
    start_offset = data.get('start_offset')
    end_offset = data.get('end_offset')
    selected_text = data.get('selected_text')
    annotation_type = data.get('annotation_type')
    color = data.get('color')
    comment = data.get('comment')

    required_fields = {
        'set_id': set_id,
        'section_id': section_id,
        'start_offset': start_offset,
        'end_offset': end_offset,
        'selected_text': selected_text,
        'annotation_type': annotation_type
    }
    missing_fields = [
        k for k, v in required_fields.items()
        if v is None or (isinstance(v, str) and v.strip() == '')
    ]
    if missing_fields:
        return jsonify({'error': f"Missing required fields: {', '.join(missing_fields)}"}), 400

    try:
        start_offset = int(start_offset)
        end_offset = int(end_offset)
    except (TypeError, ValueError):
        return jsonify({'error': 'start_offset and end_offset must be integers'}), 400

    if start_offset < 0 or end_offset <= start_offset:
        return jsonify({'error': 'Invalid offset range'}), 400

    # Validate project access only if project_id provided
    if project_id is not None:
        project = Project.query.get(project_id)
        if not project:
            return jsonify({'error': 'Task not found'}), 404
        if project.owner_id != current_user.id and current_user not in project.members:
            return jsonify({'error': 'Unauthorized access to task'}), 403

    new_ann = LabelAnnotation(
        project_id=project_id,  # None => global
        set_id=set_id,
        user_id=current_user.id,
        section_id=section_id,
        start_offset=start_offset,
        end_offset=end_offset,
        selected_text=selected_text,
        annotation_type=annotation_type,
        color=color,
        comment=comment
    )
    db.session.add(new_ann)
    db.session.commit()

    return jsonify({
        'success': True,
        'id': new_ann.id,
        'project_id': new_ann.project_id,
        'is_global': new_ann.project_id is None,
        'username': current_user.username,
        'display_name': current_user.display_name,
        'created_at': new_ann.created_at.isoformat() + 'Z'
    })


@api_bp.route('/annotations/get/<set_id>')
@login_required
def get_label_annotations(set_id):
    project_id = request.args.get('project_id', type=int)

    # If a project_id is provided, validate access to that project
    if project_id:
        project = Project.query.get(project_id)
        if not project:
            return jsonify({'error': 'Task not found'}), 404

        if project.owner_id != current_user.id and current_user not in project.members:
            return jsonify({'error': 'Unauthorized access to task'}), 403

        # Return BOTH:
        # - project-specific annotations (project_id == project_id)
        # - global annotations for this user (project_id IS NULL)
        annotations = (
            LabelAnnotation.query
            .filter(LabelAnnotation.set_id == set_id)
            .filter(LabelAnnotation.user_id == current_user.id)
            .filter(or_(LabelAnnotation.project_id == project_id,
                        LabelAnnotation.project_id.is_(None)))
            .all()
        )
    else:
        # No project specified: return only global annotations for this user
        annotations = (
            LabelAnnotation.query
            .filter(LabelAnnotation.set_id == set_id)
            .filter(LabelAnnotation.user_id == current_user.id)
            .filter(LabelAnnotation.project_id.is_(None))
            .all()
        )

    return jsonify({
        'annotations': [{
            'id': ann.id,
            'section_id': ann.section_id,
            'start_offset': ann.start_offset,
            'end_offset': ann.end_offset,
            'selected_text': ann.selected_text,
            'annotation_type': ann.annotation_type,
            'color': ann.color,
            'comment': ann.comment,
            'user_id': ann.user_id,
            'username': ann.user.username if ann.user else None,
            'display_name': ann.user.display_name if ann.user else None,
            'created_at': ann.created_at.isoformat() + 'Z' if ann.created_at else None,
            'project_id': ann.project_id,  # helpful for debugging/UI
            'is_global': ann.project_id is None
        } for ann in annotations]
    })


@api_bp.route('/annotations/delete', methods=['POST'])
@login_required
def delete_label_annotation():
    data = request.json
    ann_id = data.get('id')
    
    annotation = LabelAnnotation.query.get(ann_id)
    if not annotation:
        return jsonify({'error': 'Annotation not found'}), 404
        
    if annotation.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized. Only the creator can delete this annotation.'}), 403
        
    db.session.delete(annotation)
    db.session.commit()
    
    return jsonify({'success': True})


@api_bp.route('/query_history', methods=['GET'])
@require_feature('query_history')
def get_user_query_history():
    user_obj = current_user._get_current_object() if current_user.is_authenticated else None
    if not user_obj:
        return jsonify({'history': []}), 200

    sort_order = request.args.get('sort', 'desc').lower()
    limit = max(1, min(request.args.get('limit', default=100, type=int), 500))
    query = UserQueryHistory.query.filter_by(user_id=user_obj.id)
    
    if sort_order == 'asc':
        query = query.order_by(UserQueryHistory.timestamp.asc())
    else:
        query = query.order_by(UserQueryHistory.timestamp.desc())
        
    records = query.limit(limit).all()
    res = []
    for r in records:
        q_json = None
        if r.query_json:
            try:
                q_json = json.loads(r.query_json)
            except Exception:
                q_json = None
        res.append({
            'id': r.id,
            'query_title': r.query_title,
            'query_link': r.query_link,
            'query_json': q_json,
            'result_count': r.result_count,
            'target_db': r.target_db,
            'timestamp': r.timestamp.isoformat() + 'Z' if r.timestamp else utc_now().isoformat() + 'Z'
        })
    return jsonify({'history': res}), 200


@api_bp.route('/query_history', methods=['POST'])
@require_feature('query_history')
def save_user_query_history():
    user_obj = current_user._get_current_object() if current_user.is_authenticated else None
    if not user_obj:
        return jsonify({'success': False, 'message': 'User not authenticated'}), 200

    payload = request.get_json(silent=True) or {}
    query_title = (payload.get('query_title') or 'Search Query').strip()
    query_link = (payload.get('query_link') or '').strip()
    query_json = payload.get('query_json')
    result_count = int(payload.get('result_count') or 0)
    target_db = (payload.get('target_db') or 'oracle').strip()

    if not query_link:
        return jsonify({'error': 'query_link is required'}), 400

    q_json_str = json.dumps(query_json) if isinstance(query_json, (dict, list)) else (query_json or '')

    # Deduplicate recent identical searches within 10 seconds
    recent = UserQueryHistory.query.filter_by(
        user_id=user_obj.id,
        query_link=query_link
    ).order_by(UserQueryHistory.timestamp.desc()).first()

    if recent and (utc_now() - recent.timestamp).total_seconds() < 10:
        recent.result_count = result_count
        recent.timestamp = utc_now()
        db.session.commit()
        return jsonify({'success': True, 'id': recent.id, 'updated': True}), 200

    record = UserQueryHistory(
        user_id=user_obj.id,
        query_title=query_title,
        query_link=query_link,
        query_json=q_json_str,
        result_count=result_count,
        target_db=target_db,
        timestamp=utc_now()
    )
    db.session.add(record)
    db.session.commit()
    return jsonify({'success': True, 'id': record.id}), 201


@api_bp.route('/query_history/<int:history_id>', methods=['DELETE'])
@login_required
@require_feature('query_history')
def delete_user_query_history(history_id):
    user_obj = current_user._get_current_object()
    record = UserQueryHistory.query.filter_by(id=history_id, user_id=user_obj.id).first()
    if not record:
        return jsonify({'error': 'History record not found'}), 404
    db.session.delete(record)
    db.session.commit()
    return jsonify({'success': True}), 200


@api_bp.route('/query_history/clear', methods=['DELETE'])
@login_required
@require_feature('query_history')
def clear_user_query_history():
    user_obj = current_user._get_current_object()
    UserQueryHistory.query.filter_by(user_id=user_obj.id).delete()
    db.session.commit()
    return jsonify({'success': True}), 200
