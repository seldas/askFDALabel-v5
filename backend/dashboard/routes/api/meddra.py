"""MedDRA scanning, label MedDRA profiles, search, and FAERS MedDRA enrichment helpers."""
import logging
try:
    import defusedxml.ElementTree as ET
except ImportError:
    import xml.etree.ElementTree as ET
from flask import request, jsonify
from sqlalchemy import func, or_
from database import (
    db,
    MeddraPT,
    MeddraMDHIER,
    MeddraLLT,
    utc_now,
)
from dashboard.services.fda_client import get_label_xml
from dashboard.services.xml_handler import extract_metadata_from_xml
from dashboard.services.name_matching import separator_variants
from dashboard.services.meddra_matcher import scan_label_for_meddra
from . import api_bp

logger = logging.getLogger(__name__)


@api_bp.route('/meddra/scan_label/<set_id>')
def scan_label_meddra(set_id):
    # 1. Get XML content
    xml_content = get_label_xml(set_id)
    if not xml_content:
        return jsonify({'error': 'Label not found'}), 404

    # 2. Extract plain text (simple stripping for matching purposes)
    try:
        root = ET.fromstring(xml_content.encode('ascii', 'ignore').decode('ascii'))
        text_content = "".join(root.itertext())
    except Exception as e:
        logger.error(f"XML Parse error for MedDRA scan: {e}")
        return jsonify({'error': 'Failed to parse label'}), 500

    # 3. Scan
    found_terms = scan_label_for_meddra(text_content)
    
    # 4. Enrich with SOC info
    enriched_terms = []
    if found_terms:
        # Create a mock list for enrichment function
        mock_list = [{'term': t} for t in found_terms]
        enriched_list = enrich_faers_with_meddra(mock_list)
        
        # Transform back to simpler structure if needed, or just return
        enriched_terms = enriched_list

    return jsonify({'found_terms': enriched_terms, 'count': len(enriched_terms)})


@api_bp.route('/meddra/profile/<set_id>')
def get_label_meddra_profile(set_id):
    """
    Returns a JSON profile of all MedDRA terms found in specific SPL sections.
    This endpoint is public (no login required).
    """
    xml_content = get_label_xml(set_id)
    if not xml_content:
        return jsonify({'error': 'Label not found'}), 404

    target_sections = {
        '34066-1': 'Boxed Warning',
        '34070-3': 'Contraindications',
        '34071-1': 'Warnings and Precautions',
        '43685-7': 'Warnings and Precautions',
        '34084-4': 'Adverse Reactions'
    }

    profile_data = {
        'metadata': {
            'set_id': set_id,
            'generated_at': utc_now().isoformat() + 'Z'
        },
        'sections': [],
        'all_found_terms': []
    }

    try:
        ns = {'v3': 'urn:hl7-org:v3'}
        # Clean XML string from any non-ascii characters that might cause ET issues
        clean_xml = xml_content.encode('ascii', 'ignore').decode('ascii')
        root = ET.fromstring(clean_xml)
        
        all_terms_set = set()
        
        for section in root.findall(".//v3:section", ns):
            code_el = section.find("v3:code", ns)
            if code_el is not None:
                code_val = code_el.get('code')
                if code_val in target_sections:
                    section_name = target_sections[code_val]
                    # Extract text content from this section only
                    # We iterate through children to avoid getting text from nested subsections twice
                    # but itertext is simpler for initial extraction
                    text_content = "".join(section.itertext()).strip()
                    
                    if text_content:
                        found = scan_label_for_meddra(text_content)
                        if found:
                            # Enrich found terms for this section
                            mock_list = [{'term': t} for t in found]
                            enriched = enrich_faers_with_meddra(mock_list)
                            
                            profile_data['sections'].append({
                                'section_code': code_val,
                                'section_name': section_name,
                                'terms': enriched
                            })
                            
                            for t in found:
                                all_terms_set.add(t)

        # Final summary enrichment
        if all_terms_set:
            summary_list = [{'term': t} for t in all_terms_set]
            profile_data['all_found_terms'] = enrich_faers_with_meddra(summary_list)

        # Add label metadata to the final response
        meta = extract_metadata_from_xml(xml_content)
        if meta:
            profile_data['metadata'].update({
                'brand_name': meta.get('brand_name'),
                'generic_name': meta.get('generic_name'),
                'manufacturer': meta.get('manufacturer_name'),
                'effective_time': meta.get('effective_time')
            })

        return jsonify(profile_data)

    except Exception as e:
        logger.error(f"Error generating MedDRA profile for {set_id}: {e}")
        return jsonify({'error': str(e)}), 500


def enrich_faers_with_meddra(faers_list):
    """
    Enriches a list of FAERS results (dict with 'term') with SOC and HLT info.
    Handles both PTs and LLTs.
    """
    if not faers_list:
        return faers_list

    # Extract terms (unique, upper case)
    all_terms = set(item.get('term').upper() for item in faers_list if item.get('term'))
    if not all_terms:
        return faers_list

    enrichment_map = {}
    
    # 1. Try to match as PTs
    pt_results = db.session.query(
        MeddraPT.pt_name,
        MeddraMDHIER.soc_name,
        MeddraMDHIER.hlt_name,
        MeddraMDHIER.soc_abbrev
    ).join(
        MeddraMDHIER, MeddraPT.pt_code == MeddraMDHIER.pt_code
    ).filter(
        MeddraMDHIER.primary_soc_fg == 'Y', 
        func.upper(MeddraPT.pt_name).in_(all_terms)
    ).all()

    found_pts = set()
    for pt_name, soc_name, hlt_name, soc_abbrev in pt_results:
        u_name = pt_name.upper()
        enrichment_map[u_name] = {
            'soc': soc_name, 
            'hlt': hlt_name,
            'soc_abbrev': soc_abbrev
        }
        found_pts.add(u_name)

    # 2. Identify missing terms (potential LLTs)
    missing_terms = all_terms - found_pts
    
    if missing_terms:
        llt_results = db.session.query(
            MeddraLLT.llt_name,
            MeddraMDHIER.soc_name,
            MeddraMDHIER.hlt_name,
            MeddraMDHIER.soc_abbrev
        ).join(
            MeddraMDHIER, MeddraLLT.pt_code == MeddraMDHIER.pt_code
        ).filter(
            MeddraMDHIER.primary_soc_fg == 'Y',
            func.upper(MeddraLLT.llt_name).in_(missing_terms)
        ).all()

        for llt_name, soc_name, hlt_name, soc_abbrev in llt_results:
            u_name = llt_name.upper()
            enrichment_map[u_name] = {
                'soc': soc_name, 
                'hlt': hlt_name,
                'soc_abbrev': soc_abbrev
            }

    # 3. Update original list
    for item in faers_list:
        term = item.get('term', '').upper()
        if term in enrichment_map:
            item['soc'] = enrichment_map[term]['soc']
            item['hlt'] = enrichment_map[term]['hlt']
            item['soc_abbrev'] = enrichment_map[term]['soc_abbrev']
        else:
            item['soc'] = 'N/A'
            item['hlt'] = 'N/A'
            item['soc_abbrev'] = ''
            
    return faers_list


@api_bp.route('/meddra/search', methods=['GET'])
def meddra_search():
    query = request.args.get('q', '')
    if len(query) < 2:
        return jsonify([])
    
    try:
        # Search for PTs starting with or containing the query
        variants = separator_variants(query)
        if variants is None:
            match = func.replace(MeddraPT.pt_name, '-', ' ').ilike(f"%{query.replace('-', ' ')}%")
        else:
            match = or_(*(MeddraPT.pt_name.ilike(f'%{name}%') for name in variants))
        results = MeddraPT.query.filter(match).order_by(MeddraPT.pt_name).limit(10).all()
        
        return jsonify([pt.pt_name for pt in results])
    except Exception as e:
        logger.error(f"Error in meddra_search: {e}")
        return jsonify({'error': 'Search failed'}), 500
