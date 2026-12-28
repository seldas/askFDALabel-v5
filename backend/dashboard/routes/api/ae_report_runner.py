"""Background AE report generation engine and text/FAERS helper functions."""
import json
import re
import logging
try:
    import defusedxml.ElementTree as ET
except ImportError:
    import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from sqlalchemy import null
from database import (
    db,
    Favorite,
    ProjectAeReport,
    ProjectAeReportDetail,
    utc_now,
)
from dashboard.services.task_service import TaskService
from dashboard.services.fda_client import get_label_xml, openfda_get

logger = logging.getLogger(__name__)


def extract_ngram(text, target, n_prev=5, n_after=5):
    """Extracts a word-based n-gram around the target term."""
    # Find the target term ignoring case
    match = re.search(re.escape(target), text, re.IGNORECASE)
    if not match:
        return None
    
    start_idx, end_idx = match.span()
    
    # Get text before and after
    pre_text = text[:start_idx]
    post_text = text[end_idx:]
    
    # Split into words (handling multiple spaces/newlines)
    pre_words = pre_text.split()
    post_words = post_text.split()
    
    # Take the last N from pre and first N from post
    context_pre = " ".join(pre_words[-n_prev:]) if pre_words else ""
    context_post = " ".join(post_words[:n_after]) if post_words else ""
    
    # Reconstruct the exact matched term to preserve its casing/punctuation if needed,
    # or just use the target. Let's use the actual text from the document.
    actual_match = text[start_idx:end_idx]
    
    ngram = f"{context_pre} {actual_match} {context_post}".strip()
    return ngram


def _faers_total(drugs, period):
    values = [counts[period] for counts in drugs.values()]
    return None if any(value is None for value in values) else sum(values)


def run_ae_report_generation(task_id, report_id, project_id, target_pt):
    # This function is now called by TaskService.start_background_task
    # which provides the app_context.
    report = ProjectAeReport.query.get(report_id)
    if not report:
        return

    try:
        report.status = 'processing'
        db.session.commit()
        TaskService.update_task(task_id, progress=0, message=f"Starting AE report for {target_pt}...")

        # 1. Get all labels in project
        favorites = Favorite.query.filter_by(project_id=project_id).all()
        total_favs = len(favorites)
        report.total_labels = total_favs
        db.session.commit()

        if total_favs == 0:
            report.status = 'completed'
            report.progress = 100
            report.completed_at = utc_now()
            db.session.commit()
            TaskService.update_task(task_id, progress=100, status='completed', message="Completed (no labels in project)")
            return

        # Target sections for scan
        target_sections = {
            '34066-1': 'Boxed Warning',
            '34070-3': 'Contraindications',
            '34071-1': 'Warnings and Precautions',
            '43685-7': 'Warnings and Precautions',
            '34084-4': 'Adverse Reactions'
        }

        details_map = [] # List of dicts to store detail data before saving
        unique_drugs = {} # name -> list of indices in details_map

        # --- PHASE 1: Labeling Scan (0-50%) ---
        for i, fav in enumerate(favorites):
            db.session.refresh(report)
            if report.status != 'processing':
                return

            # A. Text Matching
            xml_content = get_label_xml(fav.set_id)
            found_sections = []
            is_labeled = False
            
            if xml_content:
                try:
                    ns = {'v3': 'urn:hl7-org:v3'}
                    root = ET.fromstring(xml_content.encode('ascii', 'ignore').decode('ascii'))
                    
                    for section in root.findall(".//v3:section", ns):
                        code_el = section.find("v3:code", ns)
                        if code_el is not None:
                            code_val = code_el.get('code')
                            if code_val in target_sections:
                                section_name = target_sections[code_val]
                                text_content = "".join(section.itertext()).strip()
                                
                                matches = re.finditer(re.escape(target_pt), text_content, re.IGNORECASE)
                                for m in matches:
                                    idx = m.start()
                                    start = max(0, idx - 400)
                                    end = min(len(text_content), idx + len(target_pt) + 400)
                                    window_text = text_content[start:end]
                                    ngram = extract_ngram(window_text, target_pt, n_prev=5, n_after=5)
                                    
                                    if ngram:
                                        is_dup = any(s['snippet'] == ngram for s in found_sections)
                                        if not is_dup:
                                            is_labeled = True
                                            found_sections.append({'section': section_name, 'snippet': ngram})
                except Exception as e:
                    logger.error(f"Error parsing XML for report {report_id}, label {fav.set_id}: {e}")

            drug_name = (fav.generic_name or fav.brand_name or "").split(',')[0].strip()
            if not drug_name or drug_name == 'N/A':
                drug_name = "Unknown"

            detail_data = {
                'set_id': fav.set_id,
                'brand_name': fav.brand_name,
                'generic_name': fav.generic_name,
                'is_labeled': is_labeled,
                'found_sections': json.dumps(found_sections),
                'drug_name_for_api': drug_name
            }
            details_map.append(detail_data)
            
            if drug_name != "Unknown":
                if drug_name not in unique_drugs:
                    unique_drugs[drug_name] = []
                unique_drugs[drug_name].append(len(details_map) - 1)

            # Update progress (0-50%)
            prog = int(((i + 1) / total_favs) * 50)
            report.progress = prog
            db.session.commit()
            TaskService.update_task(task_id, progress=prog, message=f"Scanning labels: {i+1}/{total_favs}")

        # --- PHASE 2: openFDA Scan (51-100%) ---
        unique_drug_names = [d for d in unique_drugs.keys() if d != "Unknown"]
        total_unique = len(unique_drug_names)
        
        # Prepare date ranges
        now = datetime.now()
        date_today = now.strftime('%Y%m%d')
        date_1yr_ago = (now - timedelta(days=365)).strftime('%Y%m%d')
        date_5yr_ago = (now - timedelta(days=365*5)).strftime('%Y%m%d')

        from dashboard.services.external_services import service_status
        openfda_available = service_status('openfda')['status'] != 'unavailable'

        for i, drug_name in enumerate(unique_drug_names):
            db.session.refresh(report)
            if report.status != 'processing':
                return

            counts = {'all': None, '1yr': None, '5yr': None}
            try:
                if not openfda_available:
                    raise ConnectionError('OpenFDA is unreachable from this server')
                search_base = f'(patient.drug.openfda.brand_name:"{drug_name}" OR patient.drug.openfda.generic_name:"{drug_name}") AND patient.reaction.reactionmeddrapt.exact:"{target_pt}"'
                
                # 1. All counts
                params = {'search': search_base}
                resp = openfda_get('/drug/event.json', params=params, timeout=(3, 10))
                if resp.status_code == 200:
                    counts['all'] = resp.json().get('meta', {}).get('results', {}).get('total', 0)
                    if counts['all'] == 0:
                        counts = {'all': 0, '1yr': 0, '5yr': 0}
                
                elif resp.status_code == 404:
                    counts = {'all': 0, '1yr': 0, '5yr': 0}

                if counts['all'] is not None and counts['all'] > 0:
                    # 2. Last 1 year
                    params_1y = {'search': f"{search_base} AND receivedate:[{date_1yr_ago} TO {date_today}]"}
                    resp_1y = openfda_get('/drug/event.json', params=params_1y, timeout=(3, 10))
                    if resp_1y.status_code == 200:
                        counts['1yr'] = resp_1y.json().get('meta', {}).get('results', {}).get('total', 0)
                    elif resp_1y.status_code == 404:
                        counts['1yr'] = 0
                        
                    # 3. Last 5 years
                    params_5y = {'search': f"{search_base} AND receivedate:[{date_5yr_ago} TO {date_today}]"}
                    resp_5y = openfda_get('/drug/event.json', params=params_5y, timeout=(3, 10))
                    if resp_5y.status_code == 200:
                        counts['5yr'] = resp_5y.json().get('meta', {}).get('results', {}).get('total', 0)
                    elif resp_5y.status_code == 404:
                        counts['5yr'] = 0

            except Exception as e:
                logger.error(f"FAERS error for report {report_id}, drug {drug_name}: {e}")

            # Map back to all details sharing this drug name
            for idx in unique_drugs[drug_name]:
                details_map[idx]['faers_count'] = counts['all']
                details_map[idx]['faers_1yr_count'] = counts['1yr']
                details_map[idx]['faers_5yr_count'] = counts['5yr']

            # Update progress (51-100%)
            if total_unique > 0:
                prog = 50 + int(((i + 1) / total_unique) * 50)
            else:
                prog = 100
            report.progress = prog
            db.session.commit()
            TaskService.update_task(task_id, progress=prog, message=f"Checking safety data: {i+1}/{total_unique}")

        # Final Save to DB
        for d_data in details_map:
            detail = ProjectAeReportDetail(
                report_id=report_id,
                set_id=d_data['set_id'],
                brand_name=d_data['brand_name'],
                generic_name=d_data['generic_name'],
                is_labeled=d_data['is_labeled'],
                found_sections=d_data['found_sections'],
                faers_count=d_data['faers_count'] if d_data.get('faers_count') is not None else null(),
                faers_1yr_count=d_data['faers_1yr_count'] if d_data.get('faers_1yr_count') is not None else null(),
                faers_5yr_count=d_data['faers_5yr_count'] if d_data.get('faers_5yr_count') is not None else null()
            )
            db.session.add(detail)

        report.status = 'completed'
        report.completed_at = utc_now()
        report.progress = 100
        db.session.commit()
        TaskService.update_task(task_id, progress=100, status='completed', message=f"AE report generation complete for {target_pt}")

    except Exception as e:
        logger.error(f"AE Report Generation Failed: {e}")
        report.status = 'failed'
        db.session.commit()
        TaskService.update_task(task_id, status='failed', error_details=str(e), message="Generation failed")
