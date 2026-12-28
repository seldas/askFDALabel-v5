"""SPL version history, diffing, AI change analysis, and Deep Dive peer comparison routes."""
import json
import logging
from flask import request, jsonify
from flask_login import current_user
from dashboard.services.fda_client import get_label_metadata, get_label_counts, get_rich_metadata_by_generic
from dashboard.services.fdalabel_db import FDALabelDBService
from dashboard.services.spl_version_diff import compare_spl_xml
from dashboard.services.deep_dive_service import DeepDiveService
from . import api_bp

logger = logging.getLogger(__name__)


@api_bp.route('/history/<set_id>')
def get_label_history(set_id):
    """
    Returns the version history (lineage) for a specific set_id from local database.
    """
    try:
        conn = FDALabelDBService.get_connection(force_local=True)
        if not conn:
            return jsonify({'error': 'Local database not connected'}), 503
            
        cursor = conn.cursor()
        # Query sum_spl for all versions of this set_id
        # We also join with history_analysis to see if an analysis already exists
        sql = """
            SELECT 
                s.spl_id, s.set_id, s.product_names, s.generic_names, 
                s.revised_date, s.version_number, s.is_latest, s.parent_spl_id,
                (s.revised_date IS NULL OR s.revised_date = '' OR
                 ((SELECT COUNT(*) FROM labeling.sum_spl h WHERE h.set_id = s.set_id AND h.revised_date = s.revised_date) > 1
                  AND EXISTS (SELECT 1 FROM labeling.sum_spl h WHERE h.set_id = s.set_id AND h.revised_date = s.revised_date
                    GROUP BY h.version_number
                    HAVING h.version_number IS NULL OR h.version_number <= 0 OR COUNT(*) > 1))) AS order_uncertain,
                a.executive_summary, a.is_regulatory_notable, a.last_analyzed_at
            FROM labeling.sum_spl s
            LEFT JOIN labeling.history_analysis a
              ON s.spl_id = a.current_spl_id
             AND a.raw_prompt_version = 'compact-spl-diff-v3'
             AND a.previous_spl_id = s.parent_spl_id
            WHERE s.set_id = %s
            ORDER BY s.revised_date DESC NULLS LAST, s.version_number DESC NULLS LAST, s.spl_id
        """
        cursor.execute(sql, (set_id,))
        rows = cursor.fetchall()
        cursor.close()
        conn.close()
        
        results = []
        for r in rows:
            results.append({
                'spl_id': r['spl_id'],
                'set_id': r['set_id'],
                'product_names': r['product_names'],
                'generic_names': r['generic_names'],
                'revised_date': r['revised_date'],
                'version_number': r['version_number'],
                'parent_spl_id': r['parent_spl_id'],
                'order_uncertain': bool(r['order_uncertain']),
                'is_latest': bool(r['is_latest']),
                'has_analysis': bool(r['executive_summary']),
                'executive_summary': r['executive_summary'],
                'is_regulatory_notable': bool(r['is_regulatory_notable']),
                'last_analyzed_at': r['last_analyzed_at'].isoformat() + 'Z' if r['last_analyzed_at'] else None
            })
            
        return jsonify({'results': results})
    except Exception as e:
        logger.exception(f"Error fetching label history for {set_id}: {e}")
        return jsonify({'error': str(e)}), 500


@api_bp.route('/history_by_appr_num/<appr_num>')
def get_label_history_by_appr_num(appr_num):
    """
    Returns the version history for all set_ids associated with a specific application number.
    """
    try:
        conn = FDALabelDBService.get_connection(force_local=True)
        if not conn:
            return jsonify({'error': 'Local database not connected'}), 503
            
        cursor = conn.cursor()
        
        sql = """
            SELECT 
                s.spl_id, s.set_id, s.product_names, s.generic_names, 
                s.revised_date, s.version_number, s.is_latest, s.parent_spl_id,
                (s.revised_date IS NULL OR s.revised_date = '' OR
                 ((SELECT COUNT(*) FROM labeling.sum_spl h WHERE h.set_id = s.set_id AND h.revised_date = s.revised_date) > 1
                  AND EXISTS (SELECT 1 FROM labeling.sum_spl h WHERE h.set_id = s.set_id AND h.revised_date = s.revised_date
                    GROUP BY h.version_number
                    HAVING h.version_number IS NULL OR h.version_number <= 0 OR COUNT(*) > 1))) AS order_uncertain,
                a.executive_summary, a.is_regulatory_notable, a.last_analyzed_at
            FROM labeling.sum_spl s
            LEFT JOIN labeling.history_analysis a
              ON s.spl_id = a.current_spl_id
             AND a.raw_prompt_version = 'compact-spl-diff-v3'
             AND a.previous_spl_id = s.parent_spl_id
            -- Application numbers are stored in more than one presentation
            -- (for example, NDA205767, NDA 205767, or a semicolon-separated
            -- list). Match a normalized individual application identifier.
            WHERE EXISTS (
                SELECT 1
                FROM regexp_split_to_table(COALESCE(s.appr_num, ''), '[;,]') AS app_no
                WHERE regexp_replace(UPPER(TRIM(app_no)), '[^A-Z0-9]', '', 'g')
                    = regexp_replace(UPPER(%s), '[^A-Z0-9]', '', 'g')
            )
            ORDER BY s.revised_date DESC NULLS LAST, s.version_number DESC NULLS LAST, s.spl_id
        """
        cursor.execute(sql, (appr_num,))
        rows = cursor.fetchall()
        cursor.close()
        conn.close()
        
        results = []
        for r in rows:
            results.append({
                'spl_id': r['spl_id'],
                'set_id': r['set_id'],
                'product_names': r['product_names'],
                'generic_names': r['generic_names'],
                'revised_date': r['revised_date'],
                'version_number': r['version_number'],
                'parent_spl_id': r['parent_spl_id'],
                'order_uncertain': bool(r['order_uncertain']),
                'is_latest': bool(r['is_latest']),
                'has_analysis': bool(r['executive_summary']),
                'executive_summary': r['executive_summary'],
                'is_regulatory_notable': bool(r['is_regulatory_notable']),
                'last_analyzed_at': r['last_analyzed_at'].isoformat() + 'Z' if r['last_analyzed_at'] else None
            })
            
        return jsonify({'results': results})
    except Exception as e:
        logger.exception(f"Error fetching label history for application number {appr_num}: {e}")
        return jsonify({'error': str(e)}), 500


def _validate_history_comparison_set(current_spl_id, previous_spl_id):
    """Archive comparisons are restricted to two versions of the same Set-ID."""
    conn = FDALabelDBService.get_connection(force_local=True)
    if not conn:
        return jsonify({'error': 'Local database not connected'}), 503
    try:
        cursor = conn.cursor()
        try:
            cursor.execute(
                "SELECT spl_id, set_id FROM labeling.sum_spl WHERE spl_id IN (%s, %s)",
                (current_spl_id, previous_spl_id),
            )
            records = {row['spl_id']: row['set_id'] for row in cursor.fetchall()}
        finally:
            cursor.close()
    finally:
        conn.close()
    if current_spl_id not in records or previous_spl_id not in records:
        return jsonify({'error': 'Label version not found in the local archive'}), 404
    if records[current_spl_id] != records[previous_spl_id]:
        return jsonify({'error': 'Archive comparison across different Set-IDs is not supported'}), 400
    if current_spl_id == previous_spl_id:
        return jsonify({'error': 'Select a different earlier label version'}), 400
    return None


@api_bp.route('/history/diff/<spl_id1>/<spl_id2>')
def get_history_diff(spl_id1, spl_id2):
    """
    Returns a section-by-section diff between two specific SPL versions.
    spl_id1: The newer version (Current)
    spl_id2: The older version (Previous)
    """
    try:
        validation_error = _validate_history_comparison_set(spl_id1, spl_id2)
        if validation_error is not None:
            return validation_error
        comparison = compare_spl_xml(spl_id1, spl_id2)
        if comparison is None:
            return jsonify({'error': 'Could not retrieve the exact SPL XML for one or both versions'}), 404
        return jsonify({'diff': comparison['diff'], 'comparison_scope': 'entire_spl_xml'})
    except Exception as e:
        logger.exception(f"Error generating full SPL XML history diff: {e}")
        return jsonify({'error': str(e)}), 500


@api_bp.route('/history/analyze', methods=['POST'])
def analyze_history_changes():
    """AI review of structured changes between two exact SPL versions."""
    data = request.json or {}
    current_spl_id = data.get('current_spl_id')
    previous_spl_id = data.get('previous_spl_id')
    force_refresh = data.get('force_refresh', False)

    if not current_spl_id or not previous_spl_id:
        return jsonify({'error': 'Missing spl_ids'}), 400

    try:
        validation_error = _validate_history_comparison_set(current_spl_id, previous_spl_id)
        if validation_error is not None:
            return validation_error
        if not force_refresh:
            conn = FDALabelDBService.get_connection()
            if conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT * FROM labeling.history_analysis WHERE current_spl_id = %s",
                    (current_spl_id,),
                )
                row = cursor.fetchone()
                cursor.close()
                conn.close()
                if (row and row.get('raw_prompt_version') == 'compact-spl-diff-v3'
                        and row.get('previous_spl_id') == previous_spl_id):
                    return jsonify({
                        'success': True,
                        'cached': True,
                        'analysis_json': row['analysis_json'],
                    })

        meta_new = FDALabelDBService.get_metadata_by_spl_id(current_spl_id)
        if not meta_new:
            return jsonify({'error': 'Could not retrieve metadata for current version'}), 404

        comparison = compare_spl_xml(current_spl_id, previous_spl_id, include_analysis=True)
        if comparison is None:
            return jsonify({'error': 'Could not retrieve the exact SPL XML for one or both versions'}), 404
        if not comparison['diff']:
            analysis_data = {
                'executive_summary': 'No changes were identified in the complete SPL XML documents after XML formatting normalization.',
                'changes': [],
                'regulatory_notable': False,
            }
            return jsonify({'success': True, 'analysis_json': analysis_data})

        max_xml_diff_chars = 180000
        drug_name = meta_new.get('brand_name', 'Unknown Drug')
        system_prompt = (
            'You are an expert Regulatory Affairs Specialist and Clinical Pharmacist. '
            'Compare complete FDA Structured Product Labeling (SPL) XML documents, '
            'including metadata, all sections, references, and image/media resources.'
        )
        comparison_payload = {
            'drug_name': drug_name,
            'current_spl_id': current_spl_id,
            'previous_spl_id': previous_spl_id,
            'comparison_scope': 'complete SPL XML document',
            'current_xml_line_count': comparison['current_lines'],
            'previous_xml_line_count': comparison['previous_lines'],
        }
        message_template = f"""
Compare the previous and current complete SPL XML for {drug_name}.
The supplied diff covers the entire XML document, including metadata and nonclinical sections. In compact format, SECTION identifies the section, C identifies a change block, and T identifies shared table headers/notes. A minus line is previous content, a plus line is current content, and an unprefixed line is unchanged supporting context. In XML format, the same minus/plus convention applies to XML lines. Review every meaningful change; group related changes. Inline image bytes are represented by media type, byte count, and SHA-256 fingerprint; do not infer clinical meaning from fingerprints alone. Ignore formatting-only changes.

DATA:
{json.dumps(comparison_payload, ensure_ascii=False, separators=(',', ':'))}

Return JSON only:
{{
  "executive_summary": "A concise summary of the most important changes.",
  "changes": [
    {{
      "section_title": "The XML section, element, or document metadata area",
      "change_type": "Addition | Deletion | Modification",
      "impact_category": "Safety | Efficacy | Administration | Other",
      "clinical_significance": "Explain what changed and why it matters; describe image/media changes when applicable.",
      "risk_level": "High | Medium | Low"
    }}
  ],
  "regulatory_notable": true
}}
""".strip()

        # Compare complete prompt sizes, including the format label and metadata.
        candidates = [
            (kind, message_template + f'\n\nDIFF FORMAT: {kind}\n' + diff)
            for kind, diff in comparison['analysis_candidates'].items()
            if diff.strip()
        ]
        # Empty semantic changes must never mask structural XML changes.
        if not candidates:
            return jsonify({'error': 'No analysis input could be generated. Use LabelComp for manual review.'}), 422
        input_format, user_message = min(candidates, key=lambda item: len(item[1]))
        input_chars = len(system_prompt) + len(user_message)
        logger.info('SPL analysis input: format=%s chars=%s candidates=%s', input_format, input_chars,
                    {kind: len(system_prompt) + len(message) for kind, message in candidates})
        if input_chars > max_xml_diff_chars:
            return jsonify({
                'error': (
                    f'The SPL analysis input is {input_chars:,} characters, exceeding '
                    f'the AI analysis limit of {max_xml_diff_chars:,}. The full diff remains '
                    'available for manual review. Use LabelComp beside View Label to compare these versions manually.'
                )
            }), 413

        user_obj = current_user._get_current_object()
        from dashboard.services.ai_handler import call_llm
        ai_response = call_llm(user_obj, system_prompt, user_message)
        try:
            cleaned_json = ai_response.replace('```json', '').replace('```', '').strip()
            json_start = cleaned_json.find('{')
            json_end = cleaned_json.rfind('}') + 1
            analysis_data = json.loads(cleaned_json[json_start:json_end])
        except Exception as e:
            logger.error('AI JSON Parse error for full XML history: %s. Raw: %s', e, ai_response)
            return jsonify({'error': 'AI failed to return structured data', 'raw': ai_response}), 500

        conn = FDALabelDBService.get_connection()
        if not conn:
            return jsonify({'error': 'Local database not connected'}), 503
        cursor = conn.cursor()
        sql = """
            INSERT INTO labeling.history_analysis
            (set_id, current_spl_id, previous_spl_id, executive_summary, is_regulatory_notable, analysis_json, raw_prompt_version)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (current_spl_id) DO UPDATE SET
            previous_spl_id = EXCLUDED.previous_spl_id,
            executive_summary = EXCLUDED.executive_summary,
            is_regulatory_notable = EXCLUDED.is_regulatory_notable,
            analysis_json = EXCLUDED.analysis_json,
            raw_prompt_version = EXCLUDED.raw_prompt_version,
            last_analyzed_at = CURRENT_TIMESTAMP
        """
        cursor.execute(sql, (
            meta_new['set_id'], current_spl_id, previous_spl_id,
            analysis_data.get('executive_summary'),
            analysis_data.get('regulatory_notable', False),
            json.dumps(analysis_data), 'compact-spl-diff-v3',
        ))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({'success': True, 'analysis_json': analysis_data})

    except Exception as e:
        logger.exception('Error analyzing full SPL XML history: %s', e)
        return jsonify({'error': str(e)}), 500


@api_bp.route('/history/analysis/<spl_id>')
def get_history_analysis(spl_id):
    """
    Returns the stored AI analysis for a specific SPL version.
    """
    try:
        conn = FDALabelDBService.get_connection()
        if not conn:
            return jsonify({'error': 'Local database not connected'}), 503
            
        cursor = conn.cursor()
        sql = """SELECT * FROM labeling.history_analysis
                 WHERE current_spl_id = %s AND raw_prompt_version = 'compact-spl-diff-v3'"""
        previous_spl_id = request.args.get('previous_spl_id')
        if previous_spl_id:
            sql += ' AND previous_spl_id = %s'
            cursor.execute(sql, (spl_id, previous_spl_id))
        else:
            cursor.execute(sql, (spl_id,))
        row = cursor.fetchone()
        cursor.close()
        conn.close()
        
        if not row:
            return jsonify({'found': False})
            
        return jsonify({
            'found': True,
            'analysis': {
                'executive_summary': row['executive_summary'],
                'is_regulatory_notable': bool(row['is_regulatory_notable']),
                'analysis_json': row['analysis_json'],
                'last_analyzed_at': row['last_analyzed_at'].isoformat() + 'Z' if row['last_analyzed_at'] else None
            }
        })
    except Exception as e:
        logger.exception(f"Error fetching history analysis for {spl_id}: {e}")
        return jsonify({'error': str(e)}), 500


@api_bp.route('/deep_dive/peers_count/<set_id>')
def get_peers_count(set_id):
    return jsonify({'error': 'Deep Dive function is temporarily disabled'}), 403
    """
    Fetches counts of peer labels (same name and same EPC) from various sources.
    Source can be 'local', 'oracle', or 'openfda'.
    If the current set_id is missing EPC data, it searches by Generic Name
    to borrow metadata from a richer peer record.
    """
    source = request.args.get('source', 'local').lower()
    
    # 1. Get basic metadata for the current set_id
    meta = get_label_metadata(set_id)
    if not meta:
        return jsonify({'error': 'Label metadata not found'}), 404
    
    generic_name = meta.get('generic_name')
    epc = meta.get('epc')
    
    # 2. BORROWING STRATEGY: If EPC is missing, search by Generic Name for a rich peer
    if not epc or epc.lower() == 'n/a':
        logger.info(f"EPC missing for {set_id}. Searching by generic name: {generic_name}")
        rich_meta = get_rich_metadata_by_generic(generic_name)
        if rich_meta:
            epc = rich_meta.get('epc')
            logger.info(f"Borrowed EPC for {generic_name}: {epc}")

    # Final cleanup
    if generic_name == 'n/a' or generic_name == 'Unknown Generic':
        generic_name = None
    if epc == 'n/a':
        epc = None

    results = {"source": source, "names": [], "epcs": []}

    # Helper to get detailed counts for each term
    def get_detailed_counts(name_str, epc_str, count_fn):
        # We use the original generic_name from meta to ensure target is included
        target_gn = meta.get('generic_name')
        
        names = [n.strip() for n in (name_str or "").split(',') if n.strip() and n.strip().lower() != 'n/a']
        epcs = [e.strip() for e in (epc_str or "").split(',') if e.strip() and e.strip().lower() != 'n/a']
        
        name_list = []
        for n in names:
            c = count_fn(generic_name=n)
            # Subtract 1 to show OTHER labels (peers)
            cnt = max(0, c.get('generic_count', 0) - 1)
            name_list.append({"term": n, "count": cnt})
            
        epc_list = []
        for e in epcs:
            # Pass both to ensure the target drug is included in its own EPC count 
            # (especially if EPC mappings are missing in local DB)
            c = count_fn(generic_name=target_gn, epc=e)
            # Subtract 1 to show OTHER labels in the same class
            cnt = max(0, c.get('epc_count', 0) - 1)
            epc_list.append({"term": e, "count": cnt})
            
        return name_list, epc_list

    try:
        if source == 'openfda':
            n_list, e_list = get_detailed_counts(generic_name, epc, get_label_counts)
        else:
            n_list, e_list = get_detailed_counts(generic_name, epc, FDALabelDBService.get_label_counts)
        
        results["names"] = n_list
        results["epcs"] = e_list
            
        return jsonify(results)
    except Exception as e:
        logger.error(f"Error in get_peers_count: {e}")
        return jsonify({'error': str(e)}), 500


@api_bp.route('/deep_dive/analysis/<set_id>')
def get_deep_dive_analysis(set_id):
    return jsonify({'error': 'Deep Dive function is temporarily disabled'}), 403
    """
    Runs the Phase 2 statistical analysis (TF-IDF) for the label sections.
    """
    source = request.args.get('source', 'local').lower()
    generic_names = request.args.get('generic_names')
    epcs = request.args.get('epcs')
    
    try:
        analysis = DeepDiveService.get_comparison_analysis(
            target_set_id=set_id,
            source=source,
            generic_names=generic_names,
            epcs=epcs
        )
        return jsonify(analysis)
    except Exception as e:
        logger.error(f"Error in get_deep_dive_analysis: {e}")
        return jsonify({'error': str(e)}), 500
