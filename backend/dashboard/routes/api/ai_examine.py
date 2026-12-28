"""Dashboard AI assistant endpoints and Examine prompt runner routes."""
import json
import re
import logging
import hashlib
from flask import request, jsonify
from flask_login import current_user
from database import db, ComparisonSummary, utc_now
from dashboard.services.fda_client import get_label_metadata, get_label_xml, find_labels
from dashboard.services.ai_handler import chat_with_document, summarize_comparison, get_search_helper_response
from dashboard.services.fdalabel_db import FDALabelDBService
from . import api_bp

logger = logging.getLogger(__name__)


@api_bp.route('/ai_chat', methods=['POST'])
def ai_chat():
    data = request.get_json()
    user_message = data.get('message')
    history = data.get('history', [])
    xml_content = data.get('xml_content')
    chat_type = data.get('chat_type', 'general')

    if not user_message or not xml_content:
        return jsonify({'error': 'Missing message or xml_content'}), 400

    try:
        user_obj = current_user._get_current_object() if current_user.is_authenticated else None
        response_text = chat_with_document(user_obj, user_message, history, xml_content, chat_type)
        return jsonify({'response': response_text})
    except Exception as e:
        logger.error(f"Error calling AI API: {e}, {current_user}, {chat_type}")
        return jsonify({'error': f'AI API error: {str(e)}'}), 500


@api_bp.route('/ai_search_help', methods=['POST'])
def ai_search_help():
    """Deprecated: legacy search helper endpoint (no active frontend callers)."""
    data = request.get_json()
    user_message = data.get('message')
    history = data.get('history', [])

    if not user_message:
        return jsonify({'error': 'Missing message'}), 400

    try:
        user_obj = current_user._get_current_object() if current_user.is_authenticated else None
        response_json = get_search_helper_response(user_obj, user_message, history)
        # Verify it's valid JSON
        try:
            # It might come back with markdown code blocks ```json ... ```
            cleaned = response_json.replace('```json', '').replace('```', '').strip()
            parsed = json.loads(cleaned)
            return jsonify(parsed)
        except:
            if '```json' in response_json:
                cleaned = re.search('''```json(.*?)```''', response_json, re.DOTALL).group(1).strip()
                parsed = json.loads(cleaned)
                return jsonify(parsed)
            else:
                # Fallback if AI didn't return valid JSON
                return jsonify({
                    "reply": response_json,
                    "suggested_term": None,
                    "is_final": False
                })
    except Exception as e:
        logger.error(f"Error calling AI Search Helper: {e}")
        return jsonify({'error': f'AI API error: {str(e)}'}), 500


@api_bp.route('/search_count', methods=['GET'])
def search_count():
    query = request.args.get('q')
    if not query:
        return jsonify({'count': 0, 'source': 'Unknown'})
    
    try:
        # Use find_labels with limit=1 just to get the total count
        _, total = find_labels(query, skip=0, limit=1)
        
        # Determine source
        from dashboard.services.fdalabel_db import FDALabelDBService
        if FDALabelDBService.is_internal():
            source = "FDALabel"
        elif FDALabelDBService.is_local():
            source = "LocalDB"
        else:
            source = "OpenFDA"
        
        return jsonify({'count': total, 'source': source})
    except Exception as e:
        logger.error(f"Error fetching search count: {e}")
        return jsonify({'count': 0, 'source': 'Error'})


@api_bp.route('/ai_compare_summary', methods=['POST'])
def ai_compare_summary():
    data = request.get_json()
    set_ids = data.get('set_ids', [])
    force_refresh = data.get('force_refresh', False)
    generate_if_missing = data.get('generate_if_missing', True)
    
    ids_hash = None
    ids_str = None

    # 1. Check Cache
    if set_ids:
        sorted_ids = sorted(set_ids)
        ids_str = json.dumps(sorted_ids)
        ids_hash = hashlib.sha256(ids_str.encode('utf-8')).hexdigest()
        
        if not force_refresh:
            cached = ComparisonSummary.query.filter_by(set_ids_hash=ids_hash).first()
            if cached:
                return jsonify({'summary': cached.summary_content, 'cached': True})

    if not generate_if_missing:
        return jsonify({'summary': None, 'cached': False})

    # 2. Generate
    differing_sections_data = data.get('differing_sections', [])
    label1_name = data.get('label1_name', 'Label A')
    label2_name = data.get('label2_name', 'Label B')

    if not differing_sections_data:
        return jsonify({'error': 'No differing sections provided for AI summary.'}), 400

    try:
        user_obj = current_user._get_current_object() if current_user.is_authenticated else None
        response_text = summarize_comparison(user_obj, differing_sections_data, label1_name, label2_name)
        
        # 3. Save to Cache
        if ids_hash:
            # Upsert
            existing = ComparisonSummary.query.filter_by(set_ids_hash=ids_hash).first()
            if existing:
                existing.summary_content = response_text
                existing.timestamp = utc_now()
            else:
                new_summary = ComparisonSummary(
                    set_ids_hash=ids_hash,
                    set_ids=ids_str,
                    summary_content=response_text
                )
                db.session.add(new_summary)
            db.session.commit()

        return jsonify({'summary': response_text, 'cached': False})
    except Exception as e:
        logger.error(f"Error calling AI API for comparison summary: {e}")
        return jsonify({'error': f'AI API error (Comparison): {str(e)}'}), 500


@api_bp.route('/examine/prompts', methods=['GET'])
def get_examine_prompts():
    """Returns all active pre-defined clinical query prompts, ordered for display, including sharing custom questions."""
    try:
        from database.models import ExaminePrompt
        from dashboard.services.fda_client import get_label_metadata

        set_id = request.args.get('set_id', '').strip()
        
        # 1. Base query for active, non-custom (standard) prompts
        standard_prompts = (
            ExaminePrompt.query
            .filter_by(is_active=True, is_custom=False)
            .order_by(ExaminePrompt.display_order)
            .all()
        )
        
        # 2. Get custom prompts for this set_id or same generic name
        custom_prompts = []
        if set_id:
            meta = get_label_metadata(set_id)
            raw_generic_name = meta.get('generic_name') if meta else None
            normalized_curr = None
            if raw_generic_name:
                parts = raw_generic_name.split(',')
                if parts:
                    normalized_curr = parts[0].split(';')[0].strip().lower()
            
            # Query custom prompts that are active
            all_custom = ExaminePrompt.query.filter_by(is_active=True, is_custom=True).all()
            for cp in all_custom:
                # Matches if it's the exact same set_id
                if cp.set_id == set_id:
                    custom_prompts.append(cp)
                    continue
                # Matches if generic name matches
                if normalized_curr and cp.generic_name:
                    cp_parts = cp.generic_name.split(',')
                    if cp_parts:
                        cp_normalized = cp_parts[0].split(';')[0].strip().lower()
                        if cp_normalized == normalized_curr:
                            custom_prompts.append(cp)

        results = []
        for p in standard_prompts:
            results.append({
                'id': p.id,
                'title': p.title,
                'description': p.description or '',
                'display_order': p.display_order,
                'is_custom': False,
                'is_similar': False,
            })
            
        for p in custom_prompts:
            is_similar = (p.set_id != set_id)
            results.append({
                'id': p.id,
                'title': p.title,
                'description': p.description or '',
                'display_order': p.display_order,
                'is_custom': True,
                'is_similar': is_similar,
            })

        return jsonify({'prompts': results})
    except Exception as e:
        logger.exception(f"Error fetching examine prompts: {e}")
        return jsonify({'error': str(e)}), 500


@api_bp.route('/examine/run', methods=['POST'])
def run_examine_query():
    """
    Runs (or retrieves from cache) a clinical query against a label's XML content.

    Request JSON:
        set_id          (str)   — The label's set_id.
        prompt_id       (int|str)— ID of an ExaminePrompt row, or 'custom' for a custom query.
        custom_question (str)   — The text of the custom query if prompt_id is 'custom'.
        force_refresh   (bool)  — If true, bypass cache and re-generate.

    Returns:
        {
            answer:     str   — Markdown-formatted AI answer,
            model_used: str,
            from_cache: bool,
            created_at: str (ISO),
            history_id: int,
            prompt_id:  int
        }
    """
    try:
        from database.models import ExaminePrompt, ExamineHistory
        from dashboard.services.fda_client import get_label_xml
        from dashboard.services.ai_handler import call_llm, AIClientFactory
        from dashboard.services.xml_handler import extract_sections_by_loinc

        data = request.get_json(force=True) or {}
        set_id = data.get('set_id', '').strip()
        prompt_id = data.get('prompt_id')
        force_refresh = bool(data.get('force_refresh', False))
        custom_question = data.get('custom_question', '').strip()

        if not set_id or not prompt_id:
            return jsonify({'error': 'set_id and prompt_id are required'}), 400

        if prompt_id == 'custom':
            if not custom_question:
                return jsonify({'error': 'custom_question is required for custom query'}), 400

            # Find the generic name of the current label
            from dashboard.services.fda_client import get_label_metadata
            meta = get_label_metadata(set_id)
            raw_generic = meta.get('generic_name') if meta else None
            normalized_curr = None
            if raw_generic:
                parts = raw_generic.split(',')
                if parts:
                    normalized_curr = parts[0].split(';')[0].strip().lower()

            # Check if this exact custom question already exists under this set_id or generic name
            normalized_q = custom_question.lower()
            existing_prompt = None
            all_custom = ExaminePrompt.query.filter_by(is_custom=True, is_active=True).all()
            for cp in all_custom:
                if cp.prompt_text.strip().lower() == normalized_q:
                    if cp.set_id == set_id:
                        existing_prompt = cp
                        break
                    if normalized_curr and cp.generic_name:
                        cp_parts = cp.generic_name.split(',')
                        if cp_parts:
                            cp_normalized = cp_parts[0].split(';')[0].strip().lower()
                            if cp_normalized == normalized_curr:
                                existing_prompt = cp
                                break

            if existing_prompt:
                prompt = existing_prompt
            else:
                # Create a new custom prompt
                title = custom_question
                if len(title) > 60:
                    title = title[:57] + "..."

                # Fetch maximum display_order for custom prompts to append at the end
                max_order_row = db.session.query(db.func.max(ExaminePrompt.display_order)).filter(ExaminePrompt.is_custom == True).scalar()
                next_order = (max_order_row or 999) + 1

                prompt = ExaminePrompt(
                    title=title,
                    prompt_text=custom_question,
                    description="Custom question added by user.",
                    display_order=next_order,
                    is_active=True,
                    is_custom=True,
                    set_id=set_id,
                    generic_name=raw_generic
                )
                db.session.add(prompt)
                db.session.commit()

            prompt_id = prompt.id
        else:
            try:
                prompt_id_int = int(prompt_id)
            except ValueError:
                return jsonify({'error': 'Invalid prompt_id'}), 400

            prompt = ExaminePrompt.query.get(prompt_id_int)
            if not prompt or not prompt.is_active:
                return jsonify({'error': 'Prompt not found or inactive'}), 404

        # ── 1. Check cache ───────────────────────────────────────────────────
        if not force_refresh:
            cached = (
                ExamineHistory.query
                .filter_by(set_id=set_id, prompt_id=prompt_id)
                .order_by(ExamineHistory.created_at.desc())
                .first()
            )
            if cached:
                return jsonify({
                    'answer': cached.generated_answer,
                    'model_used': cached.model_used or 'unknown',
                    'from_cache': True,
                    'created_at': cached.created_at.isoformat() + 'Z',
                    'history_id': cached.id,
                    'prompt_id': prompt_id,
                })

        # ── 2. Load label XML and extract relevant sections ──────────────────
        xml_content = get_label_xml(set_id)
        if not xml_content:
            return jsonify({'error': f'Label XML not found for set_id={set_id}'}), 404

        # For clinical queries we focus on Dosage & Administration (34068-7),
        # Warnings (43685-7), Drug Interactions (34073-7), Overdosage (34088-5),
        # Specific Populations (43684-0), and Description/Pharmacology (34089-3 / 34090-1).
        RELEVANT_LOINC = {
            '34068-7', '43685-7', '34073-7', '34088-5',
            '43684-0', '34089-3', '34090-1', '34067-9', '34084-4',
        }
        sections = extract_sections_by_loinc(xml_content)
        label_context = "\n\n".join(
            f"## {v['title']}\n{v['content']}"
            for k, v in sections.items()
            if k in RELEVANT_LOINC
        )

        if not label_context.strip():
            # Fallback: send the full raw XML (truncated for safety)
            label_context = xml_content[:80000]

        # ── 3. Build prompt and call LLM ─────────────────────────────────────
        system_prompt = (
            "You are a clinical pharmacology expert. "
            "Answer ONLY using information found in the drug labeling sections provided below. "
            "Do not invent or infer data not present in the document. "
            "Use markdown formatting (bold, bullets, numbered lists, tables where appropriate). "
            "Be precise, concise, and cite the relevant section number when quoting.\n\n"
            "--- DRUG LABEL CONTENT ---\n"
            f"{label_context}"
        )
        user_message = prompt.prompt_text

        user = current_user if current_user.is_authenticated else None
        # Determine model name before invoking the LLM
        try:
            from dashboard.services.ai_handler import AIClientFactory
            _, _, model_name = AIClientFactory.get_client(user)
        except Exception:
            model_name = 'unknown'

        answer_text = call_llm(
            user=user,
            system_prompt=system_prompt,
            user_message=user_message,
            temperature=0.1,
            max_tokens=4096,
        )

        # ── 4. Persist to history ────────────────────────────────────────────
        history_entry = ExamineHistory(
            set_id=set_id,
            prompt_id=prompt_id,
            prompt_text_snapshot=prompt.prompt_text,
            generated_answer=answer_text,
            model_used=model_name,
            user_id=user.id if user else None,
        )
        db.session.add(history_entry)
        db.session.commit()

        return jsonify({
            'answer': answer_text,
            'model_used': model_name,
            'from_cache': False,
            'created_at': history_entry.created_at.isoformat() + 'Z',
            'history_id': history_entry.id,
            'prompt_id': prompt_id,
        })

    except Exception as e:
        logger.exception(f"Error running examine query: {e}")
        return jsonify({'error': str(e)}), 500
