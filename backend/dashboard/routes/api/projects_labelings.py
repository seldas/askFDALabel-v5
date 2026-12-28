"""Project CRUD, task-from-query creation, and user labeling list routes."""
import logging
from flask import request, jsonify
from flask_login import login_required, current_user
from database import db, Project, Favorite, utc_now
from dashboard.services.fda_client import find_labels_by_set_ids
from dashboard.services.xml_handler import extract_metadata_from_xml
from dashboard.config import Config
from dashboard.services.fdalabel_db import FDALabelDBService
from . import api_bp

logger = logging.getLogger(__name__)

#: Query-result row keys -> Favorite column, most specific alias first.
#
# Two shapes reach this: the raw labelquery/execute row (Postgres column names,
# also what the Oracle compiler aliases to) and the fda_client dict. Either can
# be the source, so both spellings are accepted per field.
_TASK_LABEL_FIELDS = {
    'brand_name':         ('brand_name', 'product_names', 'PRODUCT_NAMES'),
    'generic_name':       ('generic_name', 'generic_names', 'GENERIC_NAMES'),
    'manufacturer_name':  ('manufacturer_name', 'manufacturer', 'MANUFACTURER'),
    'market_category':    ('market_category', 'market_categories', 'MARKET_CATEGORIES'),
    'application_number': ('application_number', 'appr_num', 'APPR_NUM'),
    'ndc':                ('ndc', 'ndc_codes', 'NDC_CODES'),
    'effective_time':     ('effective_time', 'revised_date', 'REVISED_DATE'),
    'active_ingredients': ('active_ingredients', 'ACTIVE_INGREDIENTS'),
    'labeling_type':      ('labeling_type', 'doc_type', 'DOC_TYPE'),
    'dosage_forms':       ('dosage_forms', 'DOSAGE_FORMS'),
    'routes':             ('routes', 'ROUTES'),
    'epc':                ('epc', 'EPC'),
}


@api_bp.route('/projects', methods=['GET', 'POST'])
@login_required
def api_projects():
    if request.method == 'POST':
        data = request.json
        title = data.get('title')
        if not title:
            return jsonify({'error': 'Title is required'}), 400
        
        count = Project.query.filter_by(owner_id=current_user.id).count()
        if count >= 100:
            return jsonify({'error': 'Task limit reached (Max 100).'}), 403
            
        max_order = db.session.query(db.func.max(Project.display_order)).filter_by(owner_id=current_user.id).scalar() or 0
        
        new_proj = Project(title=title, description=data.get('description'), owner_id=current_user.id, display_order=max_order + 1)
        db.session.add(new_proj)
        db.session.commit()
        return jsonify({'success': True, 'project': {'id': new_proj.id, 'title': new_proj.title}})
    
    not_grouped = Project.query.filter_by(owner_id=current_user.id, title="Favorite").first()
    
    other_owned = Project.query.filter(
        Project.owner_id == current_user.id, 
        Project.title != "Favorite"
    ).order_by(Project.display_order.asc(), Project.created_at.asc()).all()
    
    shared = current_user.shared_projects
    
    projects = []
    if not_grouped:
        tags_query = db.session.query(Favorite.tag).filter(
            Favorite.project_id == not_grouped.id,
            Favorite.tag != None,
            Favorite.tag != ''
        ).distinct().all()
        not_grouped_tags = [t[0] for t in tags_query]

        projects.append({
            'id': not_grouped.id, 
            'title': not_grouped.title, 
            'description': not_grouped.description or 'Default saved items workspace.',
            'created_at': not_grouped.created_at.strftime('%Y-%m-%d %H:%M') if getattr(not_grouped, 'created_at', None) else '',
            'role': 'owner', 
            'count': len(not_grouped.favorites) + len(not_grouped.comparisons), 
            'tags': not_grouped_tags,
            'is_default': True,
            'is_mutable': False
        })
        
    for p in other_owned:
        tags_query = db.session.query(Favorite.tag).filter(
            Favorite.project_id == p.id,
            Favorite.tag != None,
            Favorite.tag != ''
        ).distinct().all()
        p_tags = [t[0] for t in tags_query]

        projects.append({
            'id': p.id, 
            'title': p.title, 
            'description': p.description or '',
            'created_at': p.created_at.strftime('%Y-%m-%d %H:%M') if getattr(p, 'created_at', None) else '',
            'role': 'owner', 
            'count': len(p.favorites) + len(p.comparisons), 
            'tags': p_tags,
            'is_default': False,
            'is_mutable': True
        })
        
    for p in shared:
        tags_query = db.session.query(Favorite.tag).filter(
            Favorite.project_id == p.id,
            Favorite.tag != None,
            Favorite.tag != ''
        ).distinct().all()
        p_tags = [t[0] for t in tags_query]

        projects.append({
            'id': p.id, 
            'title': p.title, 
            'description': p.description or '',
            'created_at': p.created_at.strftime('%Y-%m-%d %H:%M') if getattr(p, 'created_at', None) else '',
            'role': 'contributor', 
            'count': len(p.favorites) + len(p.comparisons), 
            'tags': p_tags,
            'is_default': False,
            'is_mutable': False
        })
        
    return jsonify({'projects': projects})


@api_bp.route('/projects/<int:project_id>', methods=['PUT', 'DELETE'])
@login_required
def api_project_detail(project_id):
    project = Project.query.get_or_404(project_id)
    
    if project.owner_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403

    if request.method == 'DELETE':
        # Protect the 'Favorite' project from deletion
        if project.title == "Favorite":
            return jsonify({'error': 'The Favorite task is a permanent task and cannot be removed.'}), 403
        
        db.session.delete(project)
        db.session.commit()
        return jsonify({'success': True})
        
    if request.method == 'PUT':
        # Protect the 'Favorite' project from being renamed
        if project.title == "Favorite":
             return jsonify({'error': 'The Favorite task cannot be renamed.'}), 403
             
        data = request.json
        if 'title' in data:
            project.title = data['title']
        if 'description' in data:
            project.description = data['description']
        db.session.commit()
        return jsonify({'success': True})


def _favorite_fields_from_row(row):
    """Favorite column values for one query-result row, blanks normalized to 'n/a'."""
    out = {}
    for column, aliases in _TASK_LABEL_FIELDS.items():
        value = None
        for alias in aliases:
            if row.get(alias) not in (None, ''):
                value = row[alias]
                break
        if value is None:
            out[column] = 'n/a'
        elif isinstance(value, str):
            out[column] = value
        else:
            out[column] = str(value)
    return out


@api_bp.route('/create_task_from_query', methods=['POST'])
@login_required
def create_task_from_query():
    data = request.json or {}
    title = (data.get('title') or '').strip()
    set_ids = data.get('set_ids') or []
    # The caller sends the rows it already displayed. Re-querying by set_id would
    # go to the local Postgres import regardless of which database produced the
    # results, so anything the local import does not carry -- product name,
    # manufacturer, effective time -- came back blank on Oracle-sourced results.
    labels = data.get('labels') or []

    if not title:
        title = f"Query Task - {utc_now().strftime('%Y-%m-%d %H:%M')}"

    if Project.query.filter_by(owner_id=current_user.id).count() >= 100:
        return jsonify({'error': 'Task limit reached (Max 100). Cannot create new task.'}), 403

    supplied = {}
    if isinstance(labels, list):
        for row in labels:
            if not isinstance(row, dict):
                continue
            sid = str(row.get('set_id') or row.get('SET_ID') or '').strip()
            if sid:
                supplied[sid] = row

    if isinstance(set_ids, list):
        set_ids = [str(sid).strip() for sid in set_ids if str(sid).strip()]
    else:
        set_ids = []
    if not set_ids:
        # Rows alone are a complete request; the id list is redundant with them.
        set_ids = list(supplied.keys())
    set_ids = list(dict.fromkeys(set_ids))[:3000]

    new_project = Project(title=title, owner_id=current_user.id)
    db.session.add(new_project)
    db.session.commit()

    added_count = 0
    if set_ids:
        # Only ids the caller could not describe need a lookup.
        missing = [sid for sid in set_ids if sid not in supplied]
        if missing:
            from dashboard.services.fda_client import find_labels_by_set_ids
            fetched, _ = find_labels_by_set_ids(missing, skip=0, limit=3000)
            for label in (fetched or []):
                sid = str(label.get('set_id') or '').strip()
                if sid:
                    supplied[sid] = label

        fav_objects = []
        for set_id in set_ids:
            fields = _favorite_fields_from_row(supplied.get(set_id) or {})

            # Fallback to XML extraction if brand_name or manufacturer_name is missing or n/a
            brand = fields.get('brand_name') or 'n/a'
            manufacturer = fields.get('manufacturer_name') or 'n/a'
            generic = fields.get('generic_name') or 'n/a'
            if brand.lower() in ['n/a', 'unknown drug', ''] or manufacturer.lower() in ['n/a', 'unknown manufacturer', '']:
                from dashboard.services.fdalabel_db import FDALabelDBService
                from dashboard.services.xml_handler import extract_metadata_from_xml
                xml_raw, _ = FDALabelDBService.resolve_spl_xml(set_id)
                if xml_raw:
                    xml_meta = extract_metadata_from_xml(xml_raw)
                    if xml_meta:
                        xb = xml_meta.get('brand_name')
                        xg = xml_meta.get('generic_name')
                        xm = xml_meta.get('manufacturer_name')
                        if brand.lower() in ['n/a', 'unknown drug', ''] and xb and xb.lower() not in ['n/a', 'unknown drug', 'description']:
                            fields['brand_name'] = xb
                        elif brand.lower() in ['n/a', 'unknown drug', ''] and xg and xg.lower() not in ['n/a', 'unknown generic']:
                            fields['brand_name'] = xg
                        if generic.lower() in ['n/a', 'unknown generic', ''] and xg and xg.lower() not in ['n/a', 'unknown generic']:
                            fields['generic_name'] = xg
                        if manufacturer.lower() in ['n/a', 'unknown manufacturer', ''] and xm and xm.lower() not in ['n/a', 'unknown manufacturer']:
                            fields['manufacturer_name'] = xm

            new_fav = Favorite(
                user_id=current_user.id,
                project_id=new_project.id,
                set_id=set_id,
                fdalabel_link=f"https://nctr-crs.fda.gov/fdalabel/ui/search/spl/{set_id}",
                dailymed_spl_link=f"{Config.DAILYMED_URL}/dailymed/lookup.cfm?setid={set_id}",
                dailymed_pdf_link=f"{Config.DAILYMED_URL}/dailymed/getpdf.cfm?setid={set_id}",
                **fields
            )
            fav_objects.append(new_fav)
            added_count += 1

        db.session.add_all(fav_objects)
        db.session.commit()

    return jsonify({
        'success': True,
        'project_id': new_project.id,
        'project_title': new_project.title,
        'added_count': added_count
    })


@api_bp.route('/my_labelings', methods=['GET'])
@login_required
def get_my_labelings():
    try:
        # Implement logic to fetch user's projects or labelings
        # For now, return a simple response
        return jsonify({'success': True, 'message': 'My Labelings endpoint'})
    except Exception as e:
        logger.error(f"Error in get_my_labelings: {e}")
        return jsonify({'error': 'Failed to fetch my labelings'}), 500
