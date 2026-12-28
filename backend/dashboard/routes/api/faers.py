"""FAERS adverse-event summary, trend, emerging-signal, and AI rematch routes."""
import json
import re
import logging
import time
import threading
try:
    import defusedxml.ElementTree as ET
except ImportError:
    import xml.etree.ElementTree as ET
from flask import request, jsonify
from flask_login import current_user
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from database import db, AeAiAssessment, utc_now
from dashboard.services.fda_client import get_label_xml, get_faers_data, openfda_get
from dashboard.services.ai_handler import chat_with_document
from . import api_bp
from .meddra import enrich_faers_with_meddra

logger = logging.getLogger(__name__)
_faers_request_slots = threading.BoundedSemaphore(4)


@api_bp.route('/faers/<path:drug_name>')
def api_faers_data(drug_name):
    limit = request.args.get('limit', default=20, type=int)
    data = get_faers_data(drug_name, limit=limit)
    if not data:
        return jsonify({'error': 'Could not fetch data'}), 500
    
    # Enrich with MedDRA Data
    if 'reactions' in data:
        data['reactions'] = enrich_faers_with_meddra(data['reactions'])
    if 'reactions_serious' in data:
        data['reactions_serious'] = enrich_faers_with_meddra(data['reactions_serious'])
    if 'reactions_non_serious' in data:
        data['reactions_non_serious'] = enrich_faers_with_meddra(data['reactions_non_serious'])

    return jsonify(data)


@api_bp.route('/faers/trends', methods=['POST'])
def api_faers_trends():
    data = request.get_json()
    drug_name = data.get('drug_name')
    terms = data.get('terms', [])
    period = data.get('period', '5y')
    if period not in ('5y', '10y', 'all'):
        return jsonify({'error': 'Invalid trend period'}), 400

    if not drug_name or not terms:
        return jsonify({'error': 'Missing drug_name or terms'}), 400

    search_term = f'(patient.drug.openfda.brand_name:"{drug_name}" OR patient.drug.openfda.generic_name:"{drug_name}")'
    
    current_year = datetime.now().year
    range_start = datetime(1, 1, 1) if period == 'all' else datetime(current_year - (5 if period == '5y' else 10), 1, 1)
    range_end = datetime(current_year, 12, 31)
    
    trends = {}
    substitutions = {}

    for term in terms:
        try:
            term_search = f'{search_term} AND patient.reaction.reactionmeddrapt.exact:"{term}"'

            def fetch_range(start, end):
                def date_string(value):
                    return f'{value.year:04d}{value.month:02d}{value.day:02d}'

                params = {
                    'search': f'{term_search} AND receivedate:[{date_string(start)} TO {date_string(end)}]',
                    'count': 'receivedate', 'limit': 1000,
                }
                resp = openfda_get('/drug/event.json', params=params, timeout=(3, 10))
                if resp.status_code in (400, 404) and '^' in term:
                    fallback_term = term.replace('^', "'")
                    substitutions[term] = fallback_term
                    fallback_search = f'{search_term} AND patient.reaction.reactionmeddrapt.exact:"{fallback_term}"'
                    params['search'] = f'{fallback_search} AND receivedate:[{date_string(start)} TO {date_string(end)}]'
                    resp = openfda_get('/drug/event.json', params=params, timeout=(3, 10))
                if resp.status_code == 404:
                    return []
                resp.raise_for_status()
                results = resp.json().get('results', [])
                if len(results) < 1000:
                    return results
                if start >= end:
                    raise ValueError('Unable to retrieve a complete trend for this date.')
                middle = start + (end - start) // 2
                return fetch_range(start, middle) + fetch_range(middle + timedelta(days=1), end)

            raw_dates = fetch_range(range_start, range_end)
            raw_dates.sort(key=lambda x: x.get('time', ''))
            trends[term] = raw_dates
        except ValueError as e:
            return jsonify({'error': str(e)}), 503
        except Exception as e:
            logger.error(f"Error fetching trend for {term}: {e}")
            return jsonify({'error': 'FAERS trend data could not be retrieved from OpenFDA. Please try again later.'}), 503

    return jsonify({'trends': trends, 'substitutions': substitutions})


@api_bp.route('/faers/emerging', methods=['POST'])
def api_faers_emerging():
    """
    Returns the top 200 AEs in each of the all-time and recent five-year periods,
    with both period counts and exact label matches for the combined list.
    """
    data = request.get_json()
    drug_name = data.get('drug_name')
    set_id = data.get('set_id')
    if not drug_name:
        return jsonify({'error': 'Missing drug_name'}), 400

    clean_name = re.split(r'[,;]', drug_name)[0].strip()
    
    # We use openfda.brand_name OR openfda.generic_name for precision
    search_term = f'(patient.drug.openfda.brand_name:"{clean_name}" OR patient.drug.openfda.generic_name:"{clean_name}")'

    # Recent five years, using calendar years rather than an approximation.
    now = datetime.now()
    p1_end = now.strftime('%Y%m%d')
    try:
        p1_start = now.replace(year=now.year - 5).strftime('%Y%m%d')
    except ValueError:
        p1_start = now.replace(year=now.year - 5, day=28).strftime('%Y%m%d')

    try:
        def fetch_counts(start=None, end=None, terms=None):
            query = search_term
            if start and end:
                query += f' AND receivedate:[{start} TO {end}]'
            if terms:
                escaped = [term.replace('\\', '\\\\').replace('"', '\\"') for term in terms]
                query += ' AND (' + ' OR '.join(f'patient.reaction.reactionmeddrapt.exact:"{term}"' for term in escaped) + ')'
            params = {
                'search': query,
                'count': 'patient.reaction.reactionmeddrapt.exact',
                'limit': 1000
            }
            
            with _faers_request_slots:
                resp = openfda_get('/drug/event.json', params=params, timeout=(3, 15))
            if resp.status_code == 200:
                return {r['term']: r['count'] for r in resp.json().get('results', [])}
            elif resp.status_code == 404:
                return {}
            else:
                resp.raise_for_status()

        def fetch_term_count(term, start=None, end=None):
            escaped = term.replace('\\', '\\\\').replace('"', '\\"')
            query = f'{search_term} AND patient.reaction.reactionmeddrapt.exact:"{escaped}"'
            if start and end:
                query += f' AND receivedate:[{start} TO {end}]'
            params = {'search': query, 'limit': 1}
            with _faers_request_slots:
                resp = openfda_get('/drug/event.json', params=params, timeout=(3, 15))
            if resp.status_code == 404:
                return 0
            resp.raise_for_status()
            return resp.json()['meta']['results']['total']

        query_started = time.monotonic()
        with ThreadPoolExecutor(max_workers=4) as executor:
            all_future = executor.submit(fetch_counts)
            recent_future = executor.submit(fetch_counts, p1_start, p1_end)
            counts_all, counts_recent = all_future.result(), recent_future.result()
            all_terms = set(list(counts_all)[:200])
            recent_terms = set(list(counts_recent)[:200])
            # A term outside the other period's top 1000 needs a targeted count;
            # missing from an aggregation is not evidence of zero reports.
            jobs = []
            for missing, start, end, target in [
                (sorted(recent_terms - counts_all.keys()), None, None, counts_all),
                (sorted(all_terms - counts_recent.keys()), p1_start, p1_end, counts_recent),
            ]:
                for term in missing:
                    jobs.append((executor.submit(fetch_term_count, term, start, end), target, term))
            for future, target, term in jobs:
                target[term] = future.result()
        logger.info('FAERS aggregation completed in %.2fs', time.monotonic() - query_started)
        emerging_top = recent_terms
        emerging = [
            {'term': term, 'count': counts_all.get(term, 0),
             'recent_count': counts_recent.get(term, 0),
             'in_all_time': term in all_terms,
             'in_emerging': term in emerging_top, 'label_matches': []}
            for term, count in (counts_all | counts_recent).items() if term in all_terms or term in emerging_top
        ]

        # Sort by count desc
        emerging.sort(key=lambda x: x['count'], reverse=True)

        # Enrich with MedDRA (SOC, HLT info)
        if emerging:
            emerging = enrich_faers_with_meddra(emerging)
            
        # LABELING SCAN for Emerging AEs
        if set_id and emerging:
            xml_content = get_label_xml(set_id)
            if xml_content:
                try:
                    ns = {'v3': 'urn:hl7-org:v3'}
                    root = ET.fromstring(xml_content.encode('ascii', 'ignore').decode('ascii'))
                    target_sections = {
                        '34066-1': 'Boxed Warning',
                        '34070-3': 'Contraindications',
                        '34071-1': 'Warnings and Precautions',
                        '43685-7': 'Warnings and Precautions',
                        '34084-4': 'Adverse Reactions'
                    }
                    
                    # Extract text from relevant sections once
                    sections_data = []
                    for section in root.findall(".//v3:section", ns):
                        code_el = section.find("v3:code", ns)
                        if code_el is not None and code_el.get('code') in target_sections:
                            title_el = section.find("v3:title", ns)
                            title = "".join(title_el.itertext()).strip() if title_el is not None else target_sections[code_el.get('code')]
                            text = "".join(section.itertext()).strip()
                            sections_data.append({'title': title, 'text': text})
                    
                    # Match each emerging AE
                    for ae in emerging:
                        term = ae['term']
                        for sec in sections_data:
                            match = re.search(re.escape(term), sec['text'], re.IGNORECASE)
                            if match:
                                start_idx = match.start()
                                end_idx = match.end()
                                context_start = max(0, start_idx - 50)
                                context_end = min(len(sec['text']), end_idx + 100)
                                snippet = sec['text'][context_start:context_end]
                                # Add simple bolding
                                snippet = snippet.replace(sec['text'][start_idx:end_idx], f"**{sec['text'][start_idx:end_idx]}**")
                                
                                ae['label_matches'].append({
                                    'section': sec['title'],
                                    'snippet': snippet
                                })
                except Exception as xml_err:
                    logger.error(f"Error scanning XML for emerging AEs: {xml_err}")

        return jsonify({
            'emerging': [dict(ae, count=ae['recent_count']) for ae in emerging if ae['in_emerging']],
            'all_time': emerging,
            'metadata': {
                'drug': clean_name,
                'term_limit_per_period': 1000,
                'recent_period': [p1_start, p1_end],
            }
        })

    except Exception as e:
        logger.error(f"Error in api_faers_emerging: {e}")
        return jsonify({'error': str(e)}), 500


@api_bp.route('/faers/ai_results', methods=['GET'])
def api_faers_ai_results():
    set_id = request.args.get('set_id')
    drug_name = request.args.get('drug_name')
    if not set_id or not drug_name:
        return jsonify({'error': 'Missing parameters'}), 400
    
    assessment = AeAiAssessment.query.filter_by(set_id=set_id, drug_name=drug_name).first()
    if assessment:
        return jsonify({
            'results': json.loads(assessment.result_json),
            'timestamp': assessment.timestamp.isoformat() + 'Z',
            'min_count': assessment.min_count
        })
    return jsonify({'results': None})


@api_bp.route('/faers/ai_rematch', methods=['POST'])
def api_faers_ai_rematch():
    data = request.get_json()
    set_id = data.get('set_id')
    drug_name = data.get('drug_name')
    terms = data.get('terms', []) # List of {term, count}
    min_count = data.get('min_count', 10)

    if not set_id or not drug_name or not terms:
        return jsonify({'error': 'Missing parameters'}), 400

    # Filter terms by min_count
    filtered_terms = [t for t in terms if t['count'] >= min_count]
    if not filtered_terms:
        return jsonify({'error': f'No terms found with count >= {min_count}'}), 400

    xml_content = get_label_xml(set_id)
    if not xml_content:
        return jsonify({'error': 'Label not found'}), 404

    try:
        # Extract text for AI
        root = ET.fromstring(xml_content.encode('ascii', 'ignore').decode('ascii'))
        text_content = " ".join(root.itertext())
        
        # Limit text size if necessary, but label is usually okay
        # For efficiency, we only send terms AI hasn't seen or that were undocumented
        term_list_str = ", ".join([t['term'] for t in filtered_terms])

        prompt = f"""
        Analyze the provided drug labeling text for the drug "{drug_name}".
        We have a list of adverse event (AE) terms (MedDRA Preferred Terms) reported in FAERS for semantic validation against the label.
        
        TASK: For each term, determine if it is SEMANTICALLY mentioned or related in the labeling (e.g., as a different synonym, a broader category, or mentioned in a specific clinical context).
        
        AE TERMS TO CHECK: {term_list_str}
        
        OUTPUT FORMAT: You MUST return a strict JSON array of objects. No other text.
        Example format:
        [
          {{
            "term": "Term Name",
            "found": true/false,
            "section": "Section Title if found",
            "explanation": "Brief semantic explanation"
          }}
        ]
        """

        user_obj = current_user._get_current_object() if current_user.is_authenticated else None
        # We use ai_chat logic but with a specialized prompt
        ai_response = chat_with_document(user_obj, prompt, [], xml_content, chat_type='general')
        
        # Parse JSON from AI response
        try:
            # Clean possible markdown
            cleaned_json = ai_response.replace('```json', '').replace('```', '').strip()
            result_list = json.loads(cleaned_json)
        except Exception as parse_err:
            logger.error(f"AI JSON Parse Error: {parse_err}. Response: {ai_response}")
            # Try to find JSON block with regex
            match = re.search(r'\[\s*\{.*\}\s*\]', ai_response, re.DOTALL)
            if match:
                result_list = json.loads(match.group(0))
            else:
                return jsonify({'error': 'AI failed to return valid JSON format', 'raw': ai_response}), 500

        # Save to DB (Upsert)
        existing = AeAiAssessment.query.filter_by(set_id=set_id, drug_name=drug_name).first()
        if existing:
            previous_results = json.loads(existing.result_json)
            merged_results = {r['term'].upper(): r for r in previous_results}
            merged_results.update({r['term'].upper(): r for r in result_list})
            existing.result_json = json.dumps(list(merged_results.values()))
            existing.min_count = min_count
            existing.timestamp = utc_now()
        else:
            new_assessment = AeAiAssessment(
                set_id=set_id,
                drug_name=drug_name,
                result_json=json.dumps(result_list),
                min_count=min_count
            )
            db.session.add(new_assessment)
        db.session.commit()

        return jsonify({
            'results': result_list,
            'timestamp': utc_now().isoformat() + 'Z',
            'min_count': min_count
        })

    except Exception as e:
        logger.error(f"Error in api_faers_ai_rematch: {e}")
        return jsonify({'error': str(e)}), 500
