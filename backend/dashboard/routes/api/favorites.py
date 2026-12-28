"""Label favorites, comparison favorites, tagging, and bulk-favorite routes."""
import json
import re
import os
import logging
from flask import request, jsonify
from flask_login import login_required, current_user
from database import db, Project, Favorite, FavoriteComparison
from dashboard.services.fda_client import get_label_metadata, get_label_xml, find_labels, find_labels_by_set_ids
from dashboard.services.xml_handler import extract_metadata_from_xml
from dashboard.config import Config
from . import api_bp

logger = logging.getLogger(__name__)


@api_bp.route('/toggle_favorite', methods=['POST'])
@login_required
def toggle_favorite():
    data = request.get_json()
    set_id = data.get('set_id')
    project_id = data.get('project_id')
    import_id = data.get('import_id')

    if not set_id:
        return jsonify({'error': 'Missing set_id'}), 400

    if not project_id:
        target_project = Project.query.filter_by(owner_id=current_user.id, title="Favorite").first()
        if not target_project:
            target_project = Project(title="Favorite", owner_id=current_user.id, display_order=0)
            db.session.add(target_project)
            db.session.commit()
        project_id = target_project.id

    # Check for this SPECIFIC project
    favorite = Favorite.query.filter_by(set_id=set_id, project_id=project_id, user_id=current_user.id).first()
    
    if favorite:
        # If it already exists, remove it (toggle behavior)
        db.session.delete(favorite)
        db.session.commit()
        # Check if still exists in ANY other project
        still_has = Favorite.query.filter_by(set_id=set_id, user_id=current_user.id).first()
        return jsonify({'success': True, 'is_favorite': bool(still_has)})
    else:
        meta = get_label_metadata(set_id, import_id=import_id)
        if not meta:
            return jsonify({'error': 'Could not fetch label metadata'}), 404

        brand = meta.get('brand_name', 'n/a')
        manufacturer = meta.get('manufacturer_name', 'n/a')
        
        if brand.lower() in ['n/a', 'unknown drug'] or manufacturer.lower() in ['n/a', 'unknown manufacturer']:
            from dashboard.services.fda_client import get_label_xml
            from dashboard.services.xml_handler import extract_metadata_from_xml
            xml_raw = get_label_xml(set_id)
            if xml_raw:
                xml_meta = extract_metadata_from_xml(xml_raw)
                if xml_meta:
                    if brand.lower() in ['n/a', 'unknown drug'] and xml_meta.get('brand_name') and xml_meta.get('brand_name') != 'Unknown Drug':
                        brand = xml_meta['brand_name']
                    if manufacturer.lower() in ['n/a', 'unknown manufacturer'] and xml_meta.get('manufacturer_name') and xml_meta.get('manufacturer_name') != 'Unknown Manufacturer':
                        manufacturer = xml_meta['manufacturer_name']

        new_favorite = Favorite(
            user_id=current_user.id, 
            project_id=project_id,
            set_id=set_id, 
            brand_name=brand,
            generic_name=meta.get('generic_name', 'n/a'),
            manufacturer_name=manufacturer,
            market_category=meta.get('market_category', 'n/a'),
            application_number=meta.get('application_number', 'n/a'),
            ndc=meta.get('ndc', 'n/a'),
            effective_time=meta.get('effective_time', 'n/a'),
            active_ingredients=meta.get('active_ingredients', 'n/a'),
            labeling_type=meta.get('labeling_type', 'n/a'),
            dosage_forms=meta.get('dosage_forms', 'n/a'),
            routes=meta.get('routes', 'n/a'),
            epc=meta.get('epc', 'n/a'),
            fdalabel_link=f"https://nctr-crs.fda.gov/fdalabel/ui/search/spl/{set_id}",
            dailymed_spl_link=f"{Config.DAILYMED_URL}/dailymed/lookup.cfm?setid={set_id}",
            dailymed_pdf_link=f"{Config.DAILYMED_URL}/dailymed/getpdf.cfm?setid={set_id}",
            product_type=meta.get('product_type', 'n/a'),
            label_format=meta.get('label_format', 'n/a'),
            source=meta.get('source', 'n/a')
        )
        db.session.add(new_favorite)
        db.session.commit()
        return jsonify({'success': True, 'is_favorite': True})


@api_bp.route('/check_favorite/<set_id>')
def check_favorite(set_id):
    if not current_user.is_authenticated:
        return jsonify({'is_favorite': False, 'project_ids': []})
    
    favorites = Favorite.query.filter_by(set_id=set_id, user_id=current_user.id).all()
    project_ids = [f.project_id for f in favorites if f.project_id]
    
    return jsonify({
        'is_favorite': len(project_ids) > 0,
        'project_ids': project_ids
    })


@api_bp.route('/toggle_favorite_comparison', methods=['POST'])
@login_required
def toggle_favorite_comparison():
    data = request.get_json()
    set_ids = data.get('set_ids') # list
    title = data.get('title')
    project_id = data.get('project_id')

    if not set_ids:
        return jsonify({'error': 'Missing set_ids'}), 400

    set_ids.sort()
    set_ids_json = json.dumps(set_ids)

    if not project_id:
        default_proj = Project.query.filter_by(owner_id=current_user.id, title="Favorite").first()
        if default_proj:
            project_id = default_proj.id

    # Check PROJECT-WIDE
    favorite = FavoriteComparison.query.filter_by(set_ids=set_ids_json, project_id=project_id).first()
    
    # Check permissions
    project = Project.query.get(project_id)
    if not project or (project.owner_id != current_user.id and current_user not in project.members):
         return jsonify({'error': 'Unauthorized'}), 403

    if favorite:
        db.session.delete(favorite)
        db.session.commit()
        return jsonify({'success': True, 'is_favorite': False})
    else:
        new_favorite = FavoriteComparison(user_id=current_user.id, set_ids=set_ids_json, title=title, project_id=project_id)
        db.session.add(new_favorite)
        db.session.commit()
        return jsonify({'success': True, 'is_favorite': True})


@api_bp.route('/check_favorite_comparison', methods=['POST'])
def check_favorite_comparison():
    if not current_user.is_authenticated:
        return jsonify({'is_favorite': False})
    
    data = request.get_json()
    set_ids = data.get('set_ids')
    project_id = data.get('project_id')

    if not set_ids:
        return jsonify({'is_favorite': False})

    set_ids.sort()
    set_ids_json = json.dumps(set_ids)
    
    if not project_id:
        default_proj = Project.query.filter_by(owner_id=current_user.id, title="Favorite").first()
        if default_proj:
            project_id = default_proj.id

    # Check PROJECT-WIDE
    favorite = FavoriteComparison.query.filter_by(set_ids=set_ids_json, project_id=project_id).first()
    return jsonify({'is_favorite': bool(favorite)})


def _clean_fav_names(fav):
    """Ensure brand_name and generic_name are sensible and do not duplicate as 'n/a'."""
    b = (fav.brand_name or '').strip()
    g = (fav.generic_name or '').strip()
    b_bad = not b or b.lower() in ['n/a', 'unknown drug', 'description', 'none']
    g_bad = not g or g.lower() in ['n/a', 'unknown generic', 'none']
    if b_bad and not g_bad:
        b = g
    elif b_bad and g_bad:
        b = 'Unbranded Product'
    if g_bad or g.lower() == b.lower():
        g = ''
    return b, g


@api_bp.route('/favorites_data')
@login_required
def api_my_favorites():
    project_id = request.args.get('project_id', type=int)
    user_obj = current_user._get_current_object()
    
    if project_id:
        project = Project.query.get(project_id)
        if not project or (project.owner_id != user_obj.id and user_obj not in project.members):
             return jsonify({'error': 'Unauthorized'}), 403
             
        # DEDUPLICATION LOGIC:
        # If this is the owner accessing, we clean up any duplicate set_ids that might have leaked in
        if project.owner_id == user_obj.id:
            all_favs = Favorite.query.filter_by(project_id=project_id).all()
            seen_set_ids = set()
            duplicates_removed = False
            for f in all_favs:
                if f.set_id in seen_set_ids:
                    db.session.delete(f)
                    duplicates_removed = True
                else:
                    seen_set_ids.add(f.set_id)
            if duplicates_removed:
                db.session.commit()

        favorites = Favorite.query.filter_by(project_id=project_id).order_by(Favorite.timestamp.desc()).all()
        favorite_comparisons = FavoriteComparison.query.filter_by(project_id=project_id).order_by(FavoriteComparison.timestamp.desc()).all()
        
        return jsonify({
            'favorites': [{
                'id': fav.id,
                'set_id': fav.set_id,
                'brand_name': _clean_fav_names(fav)[0],
                'generic_name': _clean_fav_names(fav)[1],
                'manufacturer_name': fav.manufacturer_name or 'N/A',
                'market_category': fav.market_category,
                'application_number': fav.application_number,
                'ndc': fav.ndc,
                'effective_time': fav.effective_time,
                'tag': fav.tag,
                'timestamp': fav.timestamp.isoformat() + 'Z',
                'added_by': fav.user.display_name
            } for fav in favorites],
            'comparisons': [{
                'id': comp.id,
                'set_ids': json.loads(comp.set_ids),
                'title': comp.title,
                'timestamp': comp.timestamp.isoformat() + 'Z',
                'added_by': comp.user.display_name
            } for comp in favorite_comparisons],
            'duplicates_removed': duplicates_removed
        })
    else:
        # Global view (all projects) - less common but same logic
        favorites = Favorite.query.filter_by(user_id=user_obj.id).order_by(Favorite.timestamp.desc()).all()
        favorite_comparisons = FavoriteComparison.query.filter_by(user_id=user_obj.id).order_by(FavoriteComparison.timestamp.desc()).all()
        
        return jsonify({
            'favorites': [{
                'id': fav.id,
                'set_id': fav.set_id,
                'brand_name': _clean_fav_names(fav)[0],
                'generic_name': _clean_fav_names(fav)[1],
                'manufacturer_name': fav.manufacturer_name or 'N/A',
                'market_category': fav.market_category,
                'application_number': fav.application_number,
                'ndc': fav.ndc,
                'effective_time': fav.effective_time,
                'tag': fav.tag,
                'timestamp': fav.timestamp.isoformat() + 'Z',
                'added_by': fav.user.display_name
            } for fav in favorites],
            'comparisons': [{
                'id': comp.id,
                'set_ids': json.loads(comp.set_ids),
                'title': comp.title,
                'timestamp': comp.timestamp.isoformat() + 'Z',
                'added_by': comp.user.display_name
            } for comp in favorite_comparisons],
            'duplicates_removed': False
        })


@api_bp.route('/update_favorite_tag', methods=['POST'])
@login_required
def api_update_favorite_tag():
    data = request.json
    if not data:
        return jsonify({'error': 'Missing JSON body'}), 400
        
    project_id = data.get('project_id')
    set_id = data.get('set_id')
    tag = data.get('tag')
    
    if not project_id or not set_id:
        return jsonify({'error': 'Missing project_id or set_id'}), 400
        
    project = Project.query.get(project_id)
    if not project:
        return jsonify({'error': 'Task not found'}), 404
        
    # Check authorization
    user_obj = current_user._get_current_object()
    if project.owner_id != user_obj.id and user_obj not in project.members:
        return jsonify({'error': 'Unauthorized'}), 403
        
    favorite = Favorite.query.filter_by(project_id=project_id, set_id=set_id).first()
    if not favorite:
        return jsonify({'error': 'Labeling not found in task'}), 404
        
    # Update tag (normalize empty/whitespace tags to None, splitting by comma or semicolon)
    if tag:
        import re
        tag_val = ", ".join([t.strip() for t in re.split(r'[;,]', tag) if t.strip()])
    else:
        tag_val = None
    favorite.tag = tag_val if tag_val else None
    
    db.session.commit()
    return jsonify({'success': True})


@api_bp.route('/check_favorites_batch', methods=['POST'])
def api_check_favorites_batch():
    if not current_user.is_authenticated:
        return jsonify({})
    
    data = request.get_json()
    set_ids = data.get('set_ids', [])
    project_id = data.get('project_id')
    
    if not set_ids:
        return jsonify({})

    if not project_id:
        default_proj = Project.query.filter_by(owner_id=current_user.id, title="Favorite").first()
        if default_proj:
            project_id = default_proj.id
    
    # Check PROJECT-WIDE
    favorites = Favorite.query.filter(
        Favorite.project_id == project_id,
        Favorite.set_id.in_(set_ids)
    ).all()
    
    found_ids = {fav.set_id: True for fav in favorites}
    
    result = {}
    for sid in set_ids:
        result[sid] = found_ids.get(sid, False)
        
    return jsonify(result)


@api_bp.route('/favorite_all', methods=['POST'])
@login_required
def favorite_all():
    data = request.get_json()
    drug_name = data.get('drug_name')
    batch_id_search = data.get('batch_id_search')
    import_id = data.get('import_id')
    project_id = data.get('project_id')
    new_project_name = data.get('new_project_name')
    tags = data.get('tags')

    if tags:
        import re
        tags = ", ".join([t.strip() for t in re.split(r'[;,]', tags) if t.strip()])
    else:
        tags = None

    target_project = None
    if new_project_name:
        if Project.query.filter_by(owner_id=current_user.id).count() >= 100:
             return jsonify({'error': 'Task limit reached (Max 100). Cannot create new task.'}), 403
        
        target_project = Project(title=new_project_name, owner_id=current_user.id)
        db.session.add(target_project)
        db.session.commit()
    elif project_id:
        target_project = Project.query.get(project_id)
        if not target_project or (target_project.owner_id != current_user.id and current_user not in target_project.members):
            return jsonify({'error': 'Invalid task or unauthorized access.'}), 403
    else:
        target_project = Project.query.filter_by(owner_id=current_user.id, title="Favorite").first()
        if not target_project:
             target_project = Project(title="Favorite", owner_id=current_user.id, display_order=0)
             db.session.add(target_project)
             db.session.commit()

    labels = []
    MAX_FETCH = 1000
    
    labels_data = data.get('labels_data')
    
    if labels_data:
        labels = labels_data
    elif batch_id_search:
        ids_list = [sid.strip() for sid in batch_id_search.split(',') if sid.strip()]
        labels, _ = find_labels_by_set_ids(ids_list, skip=0, limit=MAX_FETCH)
    elif import_id:
        import_path = os.path.join(Config.UPLOAD_FOLDER, f"import_{import_id}.json")
        if os.path.exists(import_path):
            with open(import_path, 'r', encoding='utf-8') as f:
                labels = json.load(f)
    elif drug_name:
        labels, _ = find_labels(drug_name, skip=0, limit=MAX_FETCH)
    
    if not labels:
         return jsonify({'success': True, 'added_count': 0, 'project_title': target_project.title})

    added_count = 0
    for label in labels:
        set_id = label['set_id']
        # Check if already exists IN THIS PROJECT (regardless of user)
        existing = Favorite.query.filter_by(set_id=set_id, project_id=target_project.id).first()
        if not existing:
            brand = label.get('brand_name', 'n/a')
            manufacturer = label.get('manufacturer_name', 'n/a')

            # XML Fallback for favorite_all
            if brand.lower() in ['n/a', 'unknown drug'] or manufacturer.lower() in ['n/a', 'unknown manufacturer']:
                from dashboard.services.fda_client import get_label_xml
                from dashboard.services.xml_handler import extract_metadata_from_xml
                xml_raw = get_label_xml(set_id)
                if xml_raw:
                    xml_meta = extract_metadata_from_xml(xml_raw)
                    if xml_meta:
                        if brand.lower() in ['n/a', 'unknown drug'] and xml_meta.get('brand_name') and xml_meta.get('brand_name') != 'Unknown Drug':
                            brand = xml_meta['brand_name']
                        if manufacturer.lower() in ['n/a', 'unknown manufacturer'] and xml_meta.get('manufacturer_name') and xml_meta.get('manufacturer_name') != 'Unknown Manufacturer':
                            manufacturer = xml_meta['manufacturer_name']

            new_fav = Favorite(
                user_id=current_user.id,
                project_id=target_project.id,
                set_id=set_id,
                brand_name=brand,
                generic_name=label.get('generic_name', 'n/a'),
                manufacturer_name=manufacturer,
                market_category=label.get('market_category', 'n/a'),
                application_number=label.get('application_number', 'n/a'),
                ndc=label.get('ndc', 'n/a'),
                effective_time=label.get('effective_time', 'n/a'),
                # New columns
                active_ingredients=label.get('active_ingredients', 'n/a'),
                labeling_type=label.get('labeling_type', 'n/a'),
                dosage_forms=label.get('dosage_forms', 'n/a'),
                routes=label.get('routes', 'n/a'),
                epc=label.get('epc', 'n/a'),
                fdalabel_link=f"https://nctr-crs.fda.gov/fdalabel/ui/search/spl/{set_id}",
                dailymed_spl_link=f"{Config.DAILYMED_URL}/dailymed/lookup.cfm?setid={set_id}",
                dailymed_pdf_link=f"{Config.DAILYMED_URL}/dailymed/getpdf.cfm?setid={set_id}",
                product_type=label.get('product_type', 'n/a'),
                label_format=label.get('label_format', 'n/a'),
                source=label.get('source', 'n/a'),
                tag=tags
            )
            db.session.add(new_fav)
            added_count += 1
        else:
            if tags:
                existing.tag = tags
            
    db.session.commit()
    
    return jsonify({
        'success': True, 
        'added_count': added_count, 
        'project_title': target_project.title,
        'project_id': target_project.id
    })
