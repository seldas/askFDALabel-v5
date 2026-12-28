"""DILI, DICT, DIRI, and PGx assessment routes and shared assessment logic."""
import uuid
import logging
try:
    import defusedxml.ElementTree as ET
except ImportError:
    import xml.etree.ElementTree as ET
from flask import request, jsonify
from flask_login import current_user
from database import db, utc_now
from dashboard.services.fda_client import get_label_metadata, get_label_xml, openfda_get
from dashboard.services.ai_handler import generate_assessment
from dashboard.services.xml_handler import extract_metadata_from_xml
from dashboard.services.pgx_handler import run_pgx_assessment
from dashboard.prompts import (
    DILI_prompt,
    DICT_prompt,
    DIRI_prompt,
    DILI_PT_TERMS,
    DICT_PT_TERMS,
    DIRI_PT_TERMS,
)
from . import api_bp

logger = logging.getLogger(__name__)


def generic_assessment_route(set_id, tox_type, pt_terms, prompt, keyword_check_fn):
    # Check existing
    try:
        from database.models import DrugToxicity
        existing_rec = DrugToxicity.query.filter_by(
            SETID=set_id, 
            Tox_Type=tox_type, 
            is_historical=0
        ).first()

        existing_report = None
        timestamp = None

        def is_complete(report):
            if not report: return False
            if '<!-- AI response did not contain' in report: return False
            if '<div' in report or ('<!--' in report and 'evidence found' in report):
                return True
            return False

        if existing_rec and is_complete(existing_rec.AI_Summary):
            existing_report = existing_rec.AI_Summary
            timestamp = "2024-01-01T00:00:00Z"

    except Exception as e:
        logger.error(f"Database error in generic_assessment_route: {e}")
        existing_report = None
        timestamp = None
    
    # FAERS data check
    faers_data = []
    faers_error = None
    meta = get_label_metadata(set_id)
    if meta:
        brand_name = meta.get('brand_name', '').split(',')[0].strip()
        generic_name = meta.get('generic_name', '').split(',')[0].strip()

        # Use first non-N/A name
        drug_name = brand_name if (brand_name and brand_name != 'N/A') else generic_name

        if drug_name and drug_name != 'N/A':
            # Improved search: search both brand and generic in medicinalproduct field
            # and generic_name field if possible.
            # Simplified: use the provided keyword_check_fn but wrap the query logic
            def enhanced_check_fn(b_name, g_name):
                # Build an OR clause for brand and generic
                name_clause = f'(patient.drug.medicinalproduct:"{b_name}"'
                if g_name and g_name != b_name:
                    name_clause += f' OR patient.drug.medicinalproduct:"{g_name}"'
                name_clause += ')'

                # Extract the reaction part from the original fn (assuming it's after the first AND)
                original_q = keyword_check_fn(b_name)
                reaction_part = original_q.split(' AND ', 1)[1] if ' AND ' in original_q else ""

                return f'{name_clause} AND {reaction_part}'

            search_query = enhanced_check_fn(brand_name, generic_name)
            params = {
                'search': search_query,
                'count': 'patient.reaction.reactionmeddrapt.exact',
                'limit': 1000
            }
                
            try:
                resp = openfda_get('/drug/event.json', params=params, timeout=10)
                if resp.status_code == 200:
                    raw_results = resp.json().get('results', [])
                    faers_data = [item for item in raw_results if item['term'].upper() in pt_terms]
                elif resp.status_code == 404:
                    # openFDA returns 404 for "No results found"
                    faers_data = []
                else:
                    logger.warning(f"FAERS query failed: {resp.status_code}")
                    faers_error = f"API returned status {resp.status_code}"
            except Exception as e:
                logger.error(f"FAERS error: {e}")
                from dashboard.services.fda_client import handle_openfda_error
                faers_error = handle_openfda_error(e)

    return jsonify({
        'faers_data': faers_data, 
        'faers_error': faers_error,
        'existing_assessment': existing_report,
        'assessment_timestamp': timestamp
    })


def run_assessment_logic(set_id, tox_type, prompt):
    from database import db as _db
    from sqlalchemy import text as _text

    spl_id = None
    try:
        row = _db.session.execute(
            _text("SELECT spl_id FROM labeling.sum_spl WHERE set_id = :sid AND is_latest = TRUE LIMIT 1"),
            {"sid": set_id}
        ).fetchone()
        if row:
            spl_id = row[0]
        else:
            meta = get_label_metadata(set_id)
            if meta and meta.get('spl_id'):
                spl_id = meta.get('spl_id')
    except Exception as _e:
        logger.warning(f"Could not resolve spl_id for {set_id}: {_e}")

    xml_content = get_label_xml(set_id, spl_id=spl_id)
    if not xml_content:
        return jsonify({'error': "Could not retrieve label XML. "
                                 "Ensure the label exists in local storage or configured database."}), 404

    try:
        ns = {'v3': 'urn:hl7-org:v3'}
        xml_string_cleaned = xml_content.encode('ascii', 'ignore').decode('ascii')
        root = ET.fromstring(xml_string_cleaned)

        target_code_map = {
            '34066-1': 'Boxed Warning',
            '34070-3': 'Contraindications',
            '34071-1': 'Warnings and Precautions',
            '43685-7': 'Warnings and Precautions',
            '34084-4': 'Adverse Reactions',
            '34073-7': 'Drug Interactions',
            '43684-0': 'Use in Specific Populations'
        }

        aggregated_parts = []
        processed_ids = set()

        for section in root.findall(".//v3:section", ns):
            code_el = section.find("v3:code", ns)
            if code_el is None:
                continue

            code_val = code_el.get('code')
            if code_val not in target_code_map:
                continue

            sec_id = section.get('ID', str(uuid.uuid4()))
            if sec_id in processed_ids:
                continue
            processed_ids.add(sec_id)

            section_name = target_code_map[code_val]
            text_content = " ".join("".join(section.itertext()).split()).strip()

            if len(text_content) > 10:
                aggregated_parts.append(f"### {section_name}\n{text_content}")

        highlights_text = []
        for excerpt in root.findall(".//v3:excerpt", ns):
            for hl in excerpt.findall(".//v3:highlight", ns):
                hl_text = " ".join("".join(hl.itertext()).split()).strip()
                if hl_text:
                    highlights_text.append(hl_text)
        
        if highlights_text:
            aggregated_parts.insert(0, f"### Highlights of Prescribing Information\n" + "\n".join(highlights_text))

        aggregated_text = "\n\n".join(aggregated_parts)

        if not aggregated_text:
            return jsonify({'assessment_report': "No relevant sections found."})

        try:
            user_obj = current_user._get_current_object() if current_user.is_authenticated else None
            from dashboard.services.ai_handler import AIClientFactory
            provider, client, model = AIClientFactory.get_client(user_obj)
            response_text = generate_assessment(user_obj, prompt, aggregated_text)

            from bs4 import BeautifulSoup
            soup = BeautifulSoup(response_text, "html.parser")
            label_section = soup.find("div", class_="label-section")
            
            if label_section:
                clean_report = str(label_section)
            else:
                # The LLM completely failed to output the required HTML structure.
                # Do not silently default to "No Concern". Raise a 500 error to prompt a retry.
                return jsonify({'error': 'AI failed to generate a valid report format.'}), 500

            # Find the conclusion which is typically in a <p> or just text
            conclusion_text = "Unknown"
            strong_tags = label_section.find_all("strong")
            for strong in strong_tags:
                if "Conclusion:" in strong.get_text():
                    # The conclusion text might be inside another strong tag, or next to it
                    conclusion_text = strong.parent.get_text().replace("Conclusion:", "").strip()
                    break
            
            # Fallback if conclusion wasn't found by <strong>
            if conclusion_text == "Unknown":
                text = label_section.get_text(" ", strip=True).lower()
                if "most " in text:
                    conclusion_text = "Most"
                elif "less " in text:
                    conclusion_text = "Less"
                elif "no " in text:
                    conclusion_text = "No"
            
            lower_conc = conclusion_text.lower()
            if "most" in lower_conc:
                conclusion = "Most"
            elif "less" in lower_conc:
                conclusion = "Less"
            elif "no " in lower_conc or lower_conc == "no" or "precaution" in lower_conc or "unknown" in lower_conc:
                conclusion = "No"
            else:
                conclusion = "No"

            try:
                meta = extract_metadata_from_xml(xml_content) or {}
                today_str = utc_now().strftime('%Y%m%d')
                model_display = model
                current_model_str = f"{provider} ({model_display})"
                from database.models import DrugToxicity
                
                # Check if an active record already exists for this set_id and Tox_Type
                existing_rec = DrugToxicity.query.filter_by(
                    SETID=set_id, 
                    Tox_Type=tox_type, 
                    is_historical=0
                ).first()
                
                if existing_rec and existing_rec.Assessment_Date == today_str and existing_rec.AI_Model == current_model_str:
                    # Overwrite the existing record directly
                    existing_rec.Toxicity_Class = conclusion
                    existing_rec.AI_Summary = clean_report
                    existing_rec.endpoint = conclusion
                    existing_rec.Update_Notes = "Real-time Assessment"
                else:
                    if existing_rec:
                        existing_rec.is_historical = 1

                    new_rec = DrugToxicity(
                        SETID=set_id,
                        Tox_Type=tox_type,
                        is_historical=0,
                        Toxicity_Class=conclusion,
                        AI_Summary=clean_report,
                        endpoint=conclusion,
                        Update_Notes="Real-time Assessment",
                        AI_Model=current_model_str,
                        Assessment_Date=today_str
                    )
                    db.session.add(new_rec)

            except Exception as tox_err:
                logger.error(f"Failed to save to DrugToxicity during manual assessment: {tox_err}")

            db.session.commit()
            return jsonify({
                'assessment_report': clean_report,
                'toxicity_class': conclusion,
                'raw_response': response_text
            })

        except Exception as e:
            db.session.rollback()
            return jsonify({'error': f"AI Analysis Failed: {str(e)}"}), 500

    except Exception as e:
        logger.error(f"Parsing error: {e}")
        return jsonify({'error': "Error processing request"}), 500


@api_bp.route('/dili/faers/<set_id>')
def api_dili_faers(set_id):
    def check_fn(brand):
        return f'patient.drug.medicinalproduct:"{brand}" AND (patient.reaction.reactionmeddrapt:liver OR patient.reaction.reactionmeddrapt:hepatic)'
    return generic_assessment_route(set_id, 'DILI', DILI_PT_TERMS, DILI_prompt, check_fn)


@api_bp.route('/dili/assess/<set_id>')
def api_dili_assess(set_id):
    return run_assessment_logic(set_id, 'DILI', DILI_prompt)


@api_bp.route('/dict/faers/<set_id>')
def api_dict_faers(set_id):
    def check_fn(brand):
        return f'patient.drug.medicinalproduct:"{brand}" AND (patient.reaction.reactionmeddrapt:cardiac OR patient.reaction.reactionmeddrapt:heart OR patient.reaction.reactionmeddrapt:myocardial)'
    return generic_assessment_route(set_id, 'DICT', DICT_PT_TERMS, DICT_prompt, check_fn)


@api_bp.route('/dict/assess/<set_id>')
def api_dict_assess(set_id):
    return run_assessment_logic(set_id, 'DICT', DICT_prompt)


@api_bp.route('/diri/faers/<set_id>')
def api_diri_faers(set_id):
    def check_fn(brand):
        return f'patient.drug.medicinalproduct:"{brand}" AND (patient.reaction.reactionmeddrapt:renal OR patient.reaction.reactionmeddrapt:kidney)'
    return generic_assessment_route(set_id, 'DIRI', DIRI_PT_TERMS, DIRI_prompt, check_fn)


@api_bp.route('/diri/assess/<set_id>')
def api_diri_assess(set_id):
    return run_assessment_logic(set_id, 'DIRI', DIRI_prompt)


@api_bp.route('/pgx/assess/<set_id>')
def api_pgx_assess(set_id):
    try:
        force_refresh = request.args.get('refresh') == 'true'
        user_obj = current_user._get_current_object() if current_user.is_authenticated else None
        result = run_pgx_assessment(set_id, user=user_obj, force_refresh=force_refresh)
        if 'error' in result:
            err_msg = result['error']
            status_code = 404 if ('not found' in err_msg.lower() or 'could not retrieve' in err_msg.lower()) else 500
            return jsonify({'error': err_msg}), status_code
        return jsonify(result)
    except Exception as e:
        logger.exception(f"Critical error in api_pgx_assess for set_id={set_id}: {e}")
        return jsonify({'error': f'Internal Server Error during PGx assessment: {str(e)}'}), 500
