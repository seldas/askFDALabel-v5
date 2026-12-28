"""Project AE report CRUD, status polling, and JSON/Excel export routes."""
import json
import logging
from flask import request, jsonify
from flask_login import login_required, current_user
from datetime import datetime
from database import (
    db,
    Project,
    ProjectAeReport,
    ProjectAeReportDetail,
    utc_now,
)
from dashboard.services.task_service import TaskService
from . import api_bp
from .ae_report_runner import run_ae_report_generation, _faers_total

logger = logging.getLogger(__name__)


@api_bp.route('/ae_report/generate', methods=['POST'])
@login_required
def generate_ae_report():
    data = request.get_json()
    project_id = data.get('project_id')
    target_pt = data.get('target_pt')

    if not project_id or not target_pt:
        return jsonify({'error': 'Missing project_id or target_pt'}), 400

    project = Project.query.get(project_id)
    if not project or (project.owner_id != current_user.id and current_user not in project.members):
        return jsonify({'error': 'Unauthorized or task not found'}), 403

    # Create report entry
    new_report = ProjectAeReport(
        project_id=project_id,
        target_pt=target_pt,
        status='pending'
    )
    db.session.add(new_report)
    db.session.commit()

    # Create SystemTask entry
    task = TaskService.create_task(
        task_type='ae_report',
        user_id=current_user.id,
        project_id=project_id,
        message=f"Generating AE report for {target_pt}"
    )

    # Start background task
    from flask import current_app
    app = current_app._get_current_object()
    TaskService.start_background_task(
        app, task.id, run_ae_report_generation, 
        new_report.id, project_id, target_pt
    )

    return jsonify({'success': True, 'report_id': new_report.id, 'task_id': task.id})


@api_bp.route('/ae_report/reanalyze/<int:report_id>', methods=['POST'])
@login_required
def reanalyze_ae_report(report_id):
    try:
        report = ProjectAeReport.query.get_or_404(report_id)
        # Check permissions
        if report.project.owner_id != current_user.id and current_user not in report.project.members:
            return jsonify({'error': 'Unauthorized'}), 403

        # Reset report status and progress
        report.status = 'pending'
        report.progress = 0
        report.processed_labels = 0
        report.completed_at = None
        
        # Delete previous details efficiently
        ProjectAeReportDetail.query.filter_by(report_id=report.id).delete(synchronize_session=False)
            
        db.session.commit()
        logger.info(f"Re-analyzing report {report_id} for project {report.project_id}")

        # Create SystemTask entry
        task = TaskService.create_task(
            task_type='ae_report',
            user_id=current_user.id,
            project_id=report.project_id,
            message=f"Re-analyzing AE report for {report.target_pt}"
        )

        # Restart background task
        from flask import current_app
        app = current_app._get_current_object()
        TaskService.start_background_task(
            app, task.id, run_ae_report_generation, 
            report.id, report.project_id, report.target_pt
        )

        return jsonify({'success': True, 'report_id': report.id, 'task_id': task.id})
    except Exception as e:
        logger.error(f"Error in reanalyze_ae_report: {e}")
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@api_bp.route('/ae_report/status/<int:report_id>')
@login_required
def get_ae_report_status(report_id):
    report = ProjectAeReport.query.get_or_404(report_id)
    # Check permissions (through project)
    if report.project.owner_id != current_user.id and current_user not in report.project.members:
        return jsonify({'error': 'Unauthorized'}), 403

    return jsonify({
        'id': report.id,
        'status': report.status,
        'progress': report.progress,
        'processed': report.processed_labels,
        'total': report.total_labels,
        'target_pt': report.target_pt
    })


@api_bp.route('/ae_report/active_tasks')
@login_required
def get_active_ae_tasks():
    # Get all projects where user is owner or member
    user_projects = Project.query.filter(
        (Project.owner_id == current_user.id) | 
        (Project.members.contains(current_user))
    ).all()
    project_ids = [p.id for p in user_projects]
    
    active_reports = ProjectAeReport.query.filter(
        ProjectAeReport.project_id.in_(project_ids),
        ProjectAeReport.status.in_(['processing', 'pending'])
    ).all()
    
    return jsonify([{
        'id': r.id,
        'project_id': r.project_id,
        'project_title': r.project.title,
        'target_pt': r.target_pt,
        'progress': r.progress,
        'status': r.status
    } for r in active_reports])


@api_bp.route('/ae_report/list/<int:project_id>')
@login_required
def list_ae_reports(project_id):
    project = Project.query.get_or_404(project_id)
    if project.owner_id != current_user.id and current_user not in project.members:
        return jsonify({'error': 'Unauthorized'}), 403

    reports = ProjectAeReport.query.filter_by(project_id=project_id).order_by(ProjectAeReport.created_at.desc()).all()
    return jsonify([{
        'id': r.id,
        'target_pt': r.target_pt,
        'status': r.status,
        'progress': r.progress,
        'created_at': r.created_at.isoformat() + 'Z'
    } for r in reports])


@api_bp.route('/ae_report/delete/<int:report_id>', methods=['DELETE'])
@login_required
def delete_ae_report(report_id):
    logger.info(f"Attempting to delete report {report_id}...")
    try:
        report = ProjectAeReport.query.get(report_id)
        if not report:
            logger.warning(f"Report {report_id} not found for deletion.")
            return jsonify({'error': 'Report not found'}), 404

        # Check permissions (must be project owner or member)
        logger.info(f"Checking permissions for report {report_id}...")
        if report.project.owner_id != current_user.id and current_user not in report.project.members:
            return jsonify({'error': 'Unauthorized'}), 403

        # Mark as deleted first so any background thread stops
        logger.info(f"Setting status to deleted for report {report_id}...")
        report.status = 'deleted'
        db.session.commit()
        
        # Now delete the actual record (cascades to details)
        logger.info(f"Performing actual deletion of report {report_id}...")
        db.session.delete(report)
        db.session.commit()
        
        logger.info(f"Successfully deleted AE report {report_id}")
        return jsonify({'success': True})
    except Exception as e:
        logger.error(f"Error deleting AE report {report_id}: {str(e)}", exc_info=True)
        db.session.rollback()
        return jsonify({'error': f"Server error: {str(e)}"}), 500


@api_bp.route('/ae_report/detail/<int:report_id>')
@login_required
def get_ae_report_detail(report_id):
    report = ProjectAeReport.query.get_or_404(report_id)
    if report.project.owner_id != current_user.id and current_user not in report.project.members:
        return jsonify({'error': 'Unauthorized'}), 403

    details = ProjectAeReportDetail.query.filter_by(report_id=report_id).all()
    
    # Calculate Frequent Contexts Ranking with Similarity Grouping
    from difflib import SequenceMatcher
    import string
    
    def normalize_for_comparison(text):
        # Remove punctuation and normalize spaces for comparison purposes
        text = text.lower()
        text = text.translate(str.maketrans('', '', string.punctuation))
        return " ".join(text.split())

    def get_similarity(a, b):
        return SequenceMatcher(None, normalize_for_comparison(a), normalize_for_comparison(b)).ratio()

    # Clusters: { "representative_ngram": set([set_id1, set_id2...]) }
    clusters = {}
    SIMILARITY_THRESHOLD = 0.80 # Slightly lower threshold for better grouping

    for d in details:
        if d.found_sections:
            secs = json.loads(d.found_sections)
            for s in secs:
                norm = s['snippet'].strip('. ').strip()
                if not norm: continue
                
                # Check if this matches any existing cluster representative
                matched_rep = None
                for rep in clusters:
                    if get_similarity(norm, rep) >= SIMILARITY_THRESHOLD:
                        matched_rep = rep
                        break
                
                if matched_rep:
                    clusters[matched_rep].add(d.set_id)
                else:
                    # New cluster
                    clusters[norm] = {d.set_id}
    
    # Get top 20 contexts from clusters
    frequent_contexts = []
    # Sort the clusters by their unique document counts
    sorted_clusters = sorted(clusters.items(), key=lambda x: len(x[1]), reverse=True)
    
    for snippet, set_ids in sorted_clusters[:20]:
        frequent_contexts.append({
            'snippet': snippet,
            'count': len(set_ids),
            'set_ids': list(set_ids)
        })

    return jsonify({
        'report': {
            'id': report.id,
            'target_pt': report.target_pt,
            'project_title': report.project.title,
            'created_at': report.created_at.isoformat() + 'Z',
            'status': report.status,
            'faers_unavailable': any(d.faers_count is None or d.faers_1yr_count is None or d.faers_5yr_count is None for d in details)
        },
        'frequent_contexts': frequent_contexts,
        'results': [{
            'set_id': d.set_id,
            'brand_name': d.brand_name,
            'generic_name': d.generic_name,
            'is_labeled': d.is_labeled,
            'found_sections': json.loads(d.found_sections) if d.found_sections else [],
            'faers_count': d.faers_count,
            'faers_1yr_count': d.faers_1yr_count,
            'faers_5yr_count': d.faers_5yr_count
        } for d in details]
    })


@api_bp.route('/ae_report/export_json/<int:report_id>')
@login_required
def export_ae_report_json(report_id):
    report = ProjectAeReport.query.get_or_404(report_id)
    if report.project.owner_id != current_user.id and current_user not in report.project.members:
        return jsonify({'error': 'Unauthorized'}), 403

    details = ProjectAeReportDetail.query.filter_by(report_id=report_id).all()
    
    # Aggregate contexts for the export with similarity clustering
    from difflib import SequenceMatcher
    import string
    
    def normalize_for_comparison(text):
        # Remove punctuation and normalize spaces for comparison purposes
        text = text.lower()
        text = text.translate(str.maketrans('', '', string.punctuation))
        return " ".join(text.split())

    def get_similarity(a, b):
        return SequenceMatcher(None, normalize_for_comparison(a), normalize_for_comparison(b)).ratio()
        
    clusters = {} # snippet -> set of set_ids
    label_data = []
    SIMILARITY_THRESHOLD = 0.80
    
    for d in details:
        found_secs = json.loads(d.found_sections) if d.found_sections else []
        for s in found_secs:
            norm = s['snippet'].strip('. ').strip()
            if not norm: continue
            
            # Grouping logic
            matched_rep = None
            for rep in clusters:
                if get_similarity(norm, rep) >= SIMILARITY_THRESHOLD:
                    matched_rep = rep
                    break
            
            if matched_rep:
                clusters[matched_rep].add(d.set_id)
            else:
                clusters[norm] = {d.set_id}
                
        label_data.append({
            'brand_name': d.brand_name,
            'generic_name': d.generic_name,
            'set_id': d.set_id,
            'is_labeled': d.is_labeled,
            'mentions': found_secs,
            'faers_metrics': {
                'total_count': d.faers_count,
                'last_1yr_count': d.faers_1yr_count,
                'last_5yr_count': d.faers_5yr_count
            }
        })

    # Prepare AI prompt
    ai_prompt = (
        f"The following data represents a safety analysis for the MedDRA Preferred Term: '{report.target_pt}'. "
        f"It was generated from project '{report.project.title}'. "
        "The 'frequent_contexts' section ranks the most common phrasing found in FDA labeling for this term, "
        "using a similarity clustering algorithm (threshold 0.80) to group near-identical phrasing together, "
        "ignoring punctuation and whitespace during comparison. "
        "The 'label_details' section provides document-level findings, including specific snippets and FAERS (FDA Adverse Event Reporting System) counts. "
        "Null FAERS counts mean data could not be retrieved, not zero reports; do not infer absence of reports from null values. "
        "Analyze this data to identify patterns in how this adverse event is described across different drugs, "
        "correlate labeling mentions with FAERS counts, and summarize the typical clinical context (e.g., severity, population, or co-medications) "
        "associated with this event."
    )

    # Sort clusters by document frequency
    sorted_contexts = sorted(clusters.items(), key=lambda x: len(x[1]), reverse=True)

    # Calculate Unique Drug Stats for Summary
    unique_drugs = {}
    for d in details:
        name = (d.generic_name or d.brand_name or "Unknown").split(',')[0].strip()
        if name not in unique_drugs:
            unique_drugs[name] = {
                'all': d.faers_count,
                '1yr': d.faers_1yr_count,
                '5yr': d.faers_5yr_count
            }

    export_obj = {
        'metadata': {
            'report_id': report.id,
            'target_pt': report.target_pt,
            'project_title': report.project.title,
            'generated_at': utc_now().isoformat() + 'Z',
            'total_labels_analyzed': len(details)
        },
        'ai_instructions': ai_prompt,
        'summary_statistics': {
            'labeled_presence_count': len([d for d in details if d.is_labeled]),
            'total_faers_reports': _faers_total(unique_drugs, 'all'),
            'last_1yr_total': _faers_total(unique_drugs, '1yr'),
            'last_5yr_total': _faers_total(unique_drugs, '5yr')
        },
        'frequent_contexts': [
            {'snippet': s, 'document_frequency': len(set_ids)} 
            for s, set_ids in sorted_contexts[:50]
        ],
        'label_details': label_data
    }

    return jsonify(export_obj)


@api_bp.route('/ae_report/export/<int:report_id>')
@login_required
def export_ae_report(report_id):
    report = ProjectAeReport.query.get_or_404(report_id)
    if report.project.owner_id != current_user.id and current_user not in report.project.members:
        return jsonify({'error': 'Unauthorized'}), 403

    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill
    from io import BytesIO
    from flask import send_file

    details = ProjectAeReportDetail.query.filter_by(report_id=report_id).all()
    
    wb = Workbook()
    
    # Sheet 1: Summary
    ws1 = wb.active
    ws1.title = "Summary"
    
    ws1['A1'] = "AE Profile Report Summary"
    ws1['A1'].font = Font(size=14, bold=True)
    
    # Calculate Unique Drug Stats for Summary
    unique_drugs = {}
    for d in details:
        name = (d.generic_name or d.brand_name or "Unknown").split(',')[0].strip()
        if name not in unique_drugs:
            unique_drugs[name] = {
                'all': d.faers_count,
                '1yr': d.faers_1yr_count,
                '5yr': d.faers_5yr_count
            }

    summary_data = [
        ["FAERS Data", "Incomplete / unavailable; blank counts are not zero" if any(d.faers_count is None or d.faers_1yr_count is None or d.faers_5yr_count is None for d in details) else "Retrieved"],
        ["Target PT", report.target_pt],
        ["Project", report.project.title],
        ["Report Created", report.created_at.strftime('%Y-%m-%d %H:%M')],
        ["Total Labels", len(details)],
        ["Labeled Labels", len([d for d in details if d.is_labeled])],
        ["Total FAERS Reports (All)", _faers_total(unique_drugs, 'all')],
        ["FAERS Reports (Last 5 Years)", _faers_total(unique_drugs, '5yr')],
        ["FAERS Reports (Last 1 Year)", _faers_total(unique_drugs, '1yr')]
    ]
    
    for r_idx, row in enumerate(summary_data, 3):
        ws1.cell(row=r_idx, column=1, value=row[0]).font = Font(bold=True)
        ws1.cell(row=r_idx, column=2, value=row[1])

    ws1.column_dimensions['A'].width = 25
    ws1.column_dimensions['B'].width = 35

    # Sheet 2: Data
    ws2 = wb.create_sheet("Labeling Analysis")
    headers = ["Drug Name", "Generic Name", "Labeled?", "Sections Mentioned", "All Counts", "Last 5y", "Last 1y", "Set ID"]
    ws2.append(headers)
    
    # Style header
    for cell in ws2[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill(start_color="4F81BD", end_color="4F81BD", fill_type="solid")
        cell.alignment = Alignment(horizontal="center")

    for d in details:
        found_secs = json.loads(d.found_sections) if d.found_sections else []
        sec_str = ", ".join([s['section'] for s in found_secs])
        ws2.append([
            d.brand_name,
            d.generic_name,
            "Yes" if d.is_labeled else "No",
            sec_str,
            d.faers_count,
            d.faers_5yr_count,
            d.faers_1yr_count,
            d.set_id
        ])

    for col in ws2.columns:
        max_length = 0
        column = col[0].column_letter
        for cell in col:
            try:
                if len(str(cell.value)) > max_length:
                    max_length = len(str(cell.value))
            except: pass
        ws2.column_dimensions[column].width = min(40, max_length + 2)

    output = BytesIO()
    wb.save(output)
    output.seek(0)

    filename = f"AE_Report_{report.target_pt.replace(' ', '_')}_{datetime.now().strftime('%Y%m%d')}.xlsx"
    return send_file(output, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', as_attachment=True, download_name=filename)
