"""
Advanced MCP tools for askFDALabel:

1. search_by_structure   — RDKit chemical structure search (SMILES / InChI / InChIKey;
                           similarity / substructure / exact) over FDA UNII structures
                           (Oracle UNII_CHEM_STRUCT or local PostgreSQL labeling.unii_chem_struct),
                           resolved to latest FDA drug labels with RLD prioritization and optional
                           clinical section extraction.
2. audit_class_labeling  — Batch pharmacologic class (EPC) labeling audit: resolves unique
                           RLD/NDA/BLA reference products in an EPC class and extracts requested
                           SPL XML sections (e.g. Boxed Warning, Warnings and Precautions) with
                           class-wide presence summary.
3. search_within_labels  — Server-side grep across local/Oracle SPL XML clinical text for
                           keywords or regex within specified set_ids, EPC class, or drug_name,
                           returning compact matched snippets with section titles and LOINC codes.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple
import defusedxml.ElementTree as ET

from dashboard.services.fdalabel_db import FDALabelDBService

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Canonical SPL LOINC section aliases
#
# FDA SPL XML titles vary across sponsors (e.g. a Boxed Warning may be titled
# "WARNING: SERIOUS AND LIFE-THREATENING RISKS" without the words "Boxed Warning").
# Matching both title substrings and canonical LOINC codes avoids missed sections.
# ---------------------------------------------------------------------------
SECTION_LOINC_ALIASES: Dict[str, Tuple[str, ...]] = {
    "boxed warning": ("34066-1",),
    "boxed warnings": ("34066-1",),
    "black box": ("34066-1",),
    "indications": ("34067-9",),
    "indications and usage": ("34067-9",),
    "dosage": ("34068-7",),
    "dosage and administration": ("34068-7",),
    "dosage forms": ("43678-2",),
    "contraindications": ("34070-3",),
    "warnings": ("43685-7", "34071-1"),
    "warnings and precautions": ("43685-7", "34071-1"),
    "adverse reactions": ("34084-4",),
    "drug interactions": ("34073-7",),
    "use in specific populations": ("43684-0",),
    "pregnancy": ("42228-7",),
    "lactation": ("77290-5",),
    "pediatric use": ("34081-0",),
    "geriatric use": ("34082-8",),
    "overdosage": ("34088-5",),
    "clinical pharmacology": ("34090-1",),
    "mechanism of action": ("43679-0",),
    "pharmacokinetics": ("43682-4",),
    "nonclinical toxicology": ("43680-8",),
    "clinical studies": ("34092-7",),
    "patient counseling": ("34076-0",),
    "medication guide": ("42231-1",),
}


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _extract_plain_text(elem: ET.Element) -> str:
    raw = " ".join(part.strip() for part in elem.itertext() if part and part.strip())
    return re.sub(r"\s+", " ", raw).strip()


def _parse_spl_sections(xml_content: str) -> List[Dict[str, Any]]:
    """
    Parse HL7 SPL XML into a flat list of sections while preserving parent top-level
    section metadata (parent_code, parent_title) and aggregating nested subsection
    text onto parent sections whose own direct <text> is empty (standard SPL pattern
    for 5 WARNINGS AND PRECAUTIONS, 6 ADVERSE REACTIONS, etc.).
    """
    root = ET.fromstring(xml_content)
    sections: List[Dict[str, Any]] = []

    def _walk(elem: ET.Element, top_code: str = "", top_title: str = "", depth: int = 0) -> str:
        tag = _strip_ns(elem.tag)
        if tag == "section":
            code = ""
            title = ""
            direct_chunks: List[str] = []
            child_sections: List[ET.Element] = []

            for child in elem:
                ctag = _strip_ns(child.tag)
                if ctag == "code" and not code:
                    code = (child.attrib.get("code") or "").strip()
                elif ctag == "title" and not title:
                    title = _extract_plain_text(child)
                elif ctag == "text":
                    txt = _extract_plain_text(child)
                    if txt:
                        direct_chunks.append(txt)
                elif ctag == "component":
                    for sub in child:
                        if _strip_ns(sub.tag) == "section":
                            child_sections.append(sub)

            eff_title = title or (f"Section {code}" if code else "Untitled Section")
            is_top = depth == 0
            cur_top_code = code if is_top else top_code
            cur_top_title = eff_title if is_top else top_title

            direct_body = "\n".join(direct_chunks).strip()
            entry: Dict[str, Any] = {
                "code": code,
                "title": eff_title,
                "parent_code": "" if is_top else cur_top_code,
                "parent_title": "" if is_top else cur_top_title,
                "is_top_level": is_top,
                "text": direct_body,
                "full_text": direct_body,
                "char_length": len(direct_body),
            }
            if title or direct_body or child_sections:
                sections.append(entry)

            nested_texts: List[str] = []
            for sub in child_sections:
                sub_txt = _walk(sub, cur_top_code, cur_top_title, depth + 1)
                if sub_txt:
                    nested_texts.append(sub_txt)

            combined = "\n".join([p for p in [direct_body] + nested_texts if p]).strip()
            entry["full_text"] = combined
            entry["char_length"] = len(combined)
            return f"{eff_title}: {combined}" if combined else ""

        for child in elem:
            _walk(child, top_code, top_title, depth)
        return ""

    _walk(root)
    return sections


def _section_matches_query(section: Dict[str, Any], query: str, include_parent: bool = False) -> bool:
    q = query.strip().lower()
    if not q:
        return False
    alias_codes = SECTION_LOINC_ALIASES.get(q) or ()

    def _matches(code: str, title: str) -> bool:
        code_l = (code or "").strip().lower()
        title_l = (title or "").strip().lower()
        if q == code_l or q in title_l:
            return True
        if alias_codes and code_l in alias_codes:
            return True
        return False

    if _matches(section.get("code", ""), section.get("title", "")):
        return True
    if include_parent and (section.get("parent_code") or section.get("parent_title")):
        return _matches(section.get("parent_code", ""), section.get("parent_title", ""))
    return False


def _extract_sections_for_label(
    set_id: str,
    section_queries: Sequence[str],
    spl_id: Optional[str] = None,
    max_chars_per_section: int = 1200,
) -> Tuple[List[Dict[str, Any]], Optional[str], Optional[str]]:
    """Resolve SPL XML and extract requested sections. Returns (sections, source, error)."""
    xml_content, source = FDALabelDBService.resolve_spl_xml(set_id, spl_id=spl_id)
    if not xml_content:
        return [], source, "SPL XML not available"
    try:
        all_sections = _parse_spl_sections(xml_content)
    except ET.ParseError as exc:
        return [], source, f"XML parse error: {exc}"

    out: List[Dict[str, Any]] = []
    seen_idx = set()
    for q in section_queries:
        for idx, sec in enumerate(all_sections):
            if idx in seen_idx:
                continue
            if _section_matches_query(sec, q, include_parent=False):
                seen_idx.add(idx)
                body = sec.get("full_text") or sec.get("text") or ""
                txt = body[:max_chars_per_section]
                out.append({
                    "matched_query": q,
                    "code": sec["code"],
                    "title": sec["title"],
                    "text": txt,
                    "char_length": len(body),
                    "truncated": len(body) > len(txt),
                })
    return out, source, None


def _normalize_appl_digits(appr_num: Optional[str]) -> str:
    if not appr_num:
        return ""
    digits = re.sub(r"[^0-9]", "", str(appr_num))
    return digits.zfill(6) if digits else ""


def _classify_role(is_rld: bool, appr_num: str, market_cat: str) -> str:
    appr_u = (appr_num or "").upper()
    cat_u = (market_cat or "").upper()
    if is_rld:
        return "RLD"
    if appr_u.startswith("BLA") or "BLA" in cat_u:
        return "BLA"
    if appr_u.startswith("NDA") or ("NDA" in cat_u and "ANDA" not in cat_u):
        return "NDA"
    if appr_u.startswith("ANDA") or "ANDA" in cat_u:
        return "ANDA"
    if "OTC" in cat_u:
        return "OTC"
    return "OTHER"


def _is_reference_product(is_rld: bool, is_rs: bool, appr_num: str, market_cat: str) -> bool:
    if is_rld or is_rs:
        return True
    role = _classify_role(is_rld, appr_num, market_cat)
    return role in ("RLD", "BLA", "NDA")


def _load_orange_book_flags(conn) -> Dict[str, Tuple[bool, bool]]:
    """Map 6-digit appl_no -> (is_rld, is_rs) from public.orange_book."""
    flags: Dict[str, Tuple[bool, bool]] = {}
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT
                    LPAD(REGEXP_REPLACE(COALESCE(appl_no, ''), '[^0-9]', '', 'g'), 6, '0') AS norm_no,
                    BOOL_OR(UPPER(COALESCE(rld, '')) = 'YES') AS is_rld,
                    BOOL_OR(UPPER(COALESCE(rs, '')) = 'YES') AS is_rs
                FROM public.orange_book
                WHERE appl_no IS NOT NULL AND appl_no <> ''
                GROUP BY 1
            """)
            for row in cur.fetchall():
                norm_no = row["norm_no"] if isinstance(row, dict) else row[0]
                is_rld = bool(row["is_rld"] if isinstance(row, dict) else row[1])
                is_rs = bool(row["is_rs"] if isinstance(row, dict) else row[2])
                if norm_no:
                    flags[norm_no] = (is_rld, is_rs)
    except Exception as exc:
        logger.warning("Could not load Orange Book RLD flags: %s", exc)
    return flags


def _get_app_base() -> str:
    raw = (
        os.getenv("NEXT_PUBLIC_APP_BASE")
        or os.getenv("NEXT_PUBLIC_DASHBOARD_BASE")
        or "/fdalabel-v3"
    ).strip()
    if not raw or raw == "/":
        return ""
    if not raw.startswith("/"):
        raw = "/" + raw
    return raw.rstrip("/")


def _label_deep_link(set_id: str) -> str:
    if not set_id:
        return ""
    return f"{_get_app_base()}/labeling/{set_id}"


MAX_PLAIN_QUERY_LEN = 500
MAX_REGEX_QUERY_LEN = 200
MAX_REGEX_QUANTIFIER_BOUND = 50
MAX_REGEX_WILDCARDS = 3
MAX_LABEL_SCAN_SECONDS = float(os.getenv("MCP_MAX_LABEL_SCAN_SECONDS", "15.0"))


def _validate_safe_regex(pattern_str: str) -> Optional[str]:
    """
    Validate a user-supplied regex to prevent catastrophic backtracking (ReDoS).
    Returns an error message string if unsafe, or None if acceptable.
    """
    if len(pattern_str) > MAX_REGEX_QUERY_LEN:
        return f"Regex pattern exceeds maximum length ({MAX_REGEX_QUERY_LEN} characters)."

    # Reject backreferences and lookarounds (not needed for clinical text grep)
    if re.search(r"(?<!\\)\\[1-9]", pattern_str) or "(?P=" in pattern_str:
        return "Regex backreferences are not permitted."
    if re.search(r"\(\?(?:=|!|<=|<!)", pattern_str):
        return "Regex lookaround assertions are not permitted."

    # Limit wildcard repeats like .* or .+
    if len(re.findall(r"(?<!\\)\.\s*[*+]", pattern_str)) > MAX_REGEX_WILDCARDS:
        return f"Regex contains too many wildcard quantifiers (max {MAX_REGEX_WILDCARDS})."

    # Walk pattern tracking escapes, character classes, and nested quantifiers
    in_char_class = False
    escaped = False
    # Each stack frame records whether the group contains any quantifier (*, +, {m,n})
    group_has_quantifier: List[bool] = []
    i = 0
    n = len(pattern_str)
    while i < n:
        ch = pattern_str[i]
        if escaped:
            escaped = False
            i += 1
            continue
        if ch == "\\":
            escaped = True
            i += 1
            continue
        if in_char_class:
            if ch == "]":
                in_char_class = False
            i += 1
            continue
        if ch == "[":
            in_char_class = True
            i += 1
            continue
        if ch == "(":
            group_has_quantifier.append(False)
            i += 1
            continue
        if ch == ")":
            inner_quantified = group_has_quantifier.pop() if group_has_quantifier else False
            # Look ahead to see if this group itself is quantified
            j = i + 1
            group_is_quantified = False
            if j < n and pattern_str[j] in ("*", "+"):
                group_is_quantified = True
            elif j < n and pattern_str[j] == "{":
                m_q = re.match(r"\{(\d+)(?:,(\d*))?\}", pattern_str[j:])
                if m_q:
                    hi_str = m_q.group(2)
                    lo_val = int(m_q.group(1))
                    if hi_str is None:
                        group_is_quantified = lo_val > 1
                    elif hi_str == "":
                        group_is_quantified = True
                    else:
                        group_is_quantified = int(hi_str) > 1
            if inner_quantified and group_is_quantified:
                return "Nested quantifiers in regex are not permitted (ReDoS protection)."
            if (inner_quantified or group_is_quantified) and group_has_quantifier:
                group_has_quantifier[-1] = True
            i += 1
            continue
        if ch in ("*", "+"):
            if group_has_quantifier:
                group_has_quantifier[-1] = True
            i += 1
            continue
        if ch == "{":
            m_q = re.match(r"\{(\d+)(?:,(\d*))?\}", pattern_str[i:])
            if m_q:
                lo_val = int(m_q.group(1))
                hi_str = m_q.group(2)
                hi_val = int(hi_str) if (hi_str is not None and hi_str != "") else lo_val
                if lo_val > MAX_REGEX_QUANTIFIER_BOUND or hi_val > MAX_REGEX_QUANTIFIER_BOUND:
                    return f"Regex repetition bound exceeds maximum ({MAX_REGEX_QUANTIFIER_BOUND})."
                if group_has_quantifier and (hi_str == "" or hi_val > 1):
                    group_has_quantifier[-1] = True
                i += len(m_q.group(0))
                continue
        i += 1

    return None


# ---------------------------------------------------------------------------
# Local PostgreSQL RDKit Structure Library Cache (active SPL UNIIs)
# ---------------------------------------------------------------------------

class _LocalStructureLibrary:
    __slots__ = ("uniis", "terms", "smiles", "blobs", "morgans", "patterns", "built_at", "skipped")

    def __init__(self) -> None:
        self.uniis: List[str] = []
        self.terms: List[str] = []
        self.smiles: List[str] = []
        self.blobs: List[bytes] = []
        self.morgans: List[Any] = []
        self.patterns: List[Any] = []
        self.built_at: float = 0.0
        self.skipped: int = 0

    @property
    def size(self) -> int:
        return len(self.uniis)

    @property
    def age(self) -> float:
        return time.time() - self.built_at


_local_struct_lib: Optional[_LocalStructureLibrary] = None
_local_struct_lock = threading.Lock()
_LOCAL_STRUCT_TTL = int(os.getenv("CHEMSEARCH_STRUCT_TTL", 24 * 3600))


def _get_local_structure_library(conn) -> _LocalStructureLibrary:
    """Build or return cached RDKit fingerprint library for active SPL UNIIs in PostgreSQL."""
    global _local_struct_lib
    from chemsearch.blueprint import Chem, FINGERPRINT_AVAILABLE, _FP_BITS, _morgan_fp

    lib = _local_struct_lib
    if lib is not None and lib.age < _LOCAL_STRUCT_TTL:
        return lib

    with _local_struct_lock:
        lib = _local_struct_lib
        if lib is not None and lib.age < _LOCAL_STRUCT_TTL:
            return lib

        t0 = time.perf_counter()
        new_lib = _LocalStructureLibrary()

        with conn.cursor() as cur:
            cur.execute("""
                SELECT u.unii, COALESCE(u.preferred_term, '') AS preferred_term, u.smiles
                FROM labeling.unii_chem_struct u
                WHERE u.smiles IS NOT NULL AND u.smiles <> ''
                  AND EXISTS (
                      SELECT 1
                      FROM labeling.active_ingredients_map m
                      WHERE m.unii = u.unii AND m.is_active = 1
                  )
            """)
            rows = cur.fetchall()

        for r in rows:
            unii = r["unii"] if isinstance(r, dict) else r[0]
            term = r["preferred_term"] if isinstance(r, dict) else r[1]
            smi = r["smiles"] if isinstance(r, dict) else r[2]
            try:
                mol = Chem.MolFromSmiles(smi)
            except Exception:
                mol = None
            if mol is None:
                new_lib.skipped += 1
                continue
            try:
                pattern = Chem.PatternFingerprint(mol, fpSize=_FP_BITS)
                morgan = _morgan_fp(mol) if FINGERPRINT_AVAILABLE else None
                blob = mol.ToBinary()
            except Exception:
                new_lib.skipped += 1
                continue

            new_lib.uniis.append(unii)
            new_lib.terms.append(term)
            new_lib.smiles.append(smi)
            new_lib.blobs.append(blob)
            new_lib.patterns.append(pattern)
            if morgan is not None:
                new_lib.morgans.append(morgan)

        new_lib.built_at = time.time()
        logger.info(
            "mcp search_by_structure: built local RDKit library (%d active UNIIs, %d skipped) in %.2fs",
            new_lib.size,
            new_lib.skipped,
            time.perf_counter() - t0,
        )
        _local_struct_lib = new_lib
        return new_lib


# ---------------------------------------------------------------------------
# Tool 1: search_by_structure
# ---------------------------------------------------------------------------

def handle_search_by_structure(args: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """
    Search FDA-approved drug labels by chemical structure (SMILES, InChI, or InChIKey)
    using RDKit Morgan Tanimoto similarity, substructure, or exact match.
    """
    from chemsearch.blueprint import (
        Chem,
        DataStructs,
        FINGERPRINT_AVAILABLE,
        RDKIT_AVAILABLE,
        _FP_BITS,
        _morgan_fp,
        _parse_input,
    )

    raw_structure = (args.get("structure") or "").strip()
    if not raw_structure:
        return {"error": "structure (SMILES, InChI, or InChIKey) is required."}

    if not RDKIT_AVAILABLE:
        return {"error": "RDKit is not installed on this server; chemical structure search is unavailable."}

    match_type = (args.get("match_type") or "similarity").strip().lower()
    if match_type not in ("similarity", "substructure", "exact"):
        return {"error": "match_type must be one of: similarity, substructure, exact."}

    if match_type == "similarity" and not FINGERPRINT_AVAILABLE:
        return {"error": "RDKit Morgan fingerprint generator is unavailable on this server."}

    try:
        threshold = float(args.get("threshold", 0.7))
    except (TypeError, ValueError):
        threshold = 0.7
    threshold = max(0.3, min(1.0, threshold))

    rld_only = bool(args.get("rld_only", True))
    limit = max(1, min(int(args.get("limit", 10)), 20))
    include_sections = [
        str(s).strip() for s in (args.get("include_sections") or []) if str(s).strip()
    ]
    max_chars_per_section = max(200, min(int(args.get("max_chars_per_section", 800)), 2500))

    parsed = _parse_input(raw_structure)
    if parsed.get("error"):
        return {"error": parsed["error"], "input_format": parsed.get("fmt")}

    canonical_smiles = parsed["canonical"]
    query_mol = Chem.MolFromSmiles(canonical_smiles)
    if query_mol is None:
        return {"error": "Failed to build RDKit molecule from canonical SMILES."}

    # Try local PostgreSQL structure library first (fast, always available locally);
    # if empty or missing table, fall back to Oracle UNII_CHEM_STRUCT if connected.
    pg_conn = FDALabelDBService.get_postgres_connection()
    if pg_conn is None:
        return {"error": "PostgreSQL database is unavailable."}

    try:
        lib = _get_local_structure_library(pg_conn)
        if lib.size == 0:
            return {
                "error": (
                    "Local chemical structure table labeling.unii_chem_struct is empty. "
                    "Run backend/database/scripts/db_14_import_unii_structures.py to import FDA UNII SMILES."
                )
            }

        matched_entries: List[Tuple[str, str, str, Optional[float]]] = []

        if match_type == "exact":
            for i, smi in enumerate(lib.smiles):
                try:
                    m = Chem.Mol(lib.blobs[i])
                    if Chem.MolToSmiles(m) == canonical_smiles:
                        matched_entries.append((lib.uniis[i], lib.terms[i], smi, 1.0))
                except Exception:
                    continue
        elif match_type == "substructure":
            query_pattern = Chem.PatternFingerprint(query_mol, fpSize=_FP_BITS)
            for i, pattern in enumerate(lib.patterns):
                if not DataStructs.AllProbeBitsMatch(query_pattern, pattern):
                    continue
                try:
                    m = Chem.Mol(lib.blobs[i])
                except Exception:
                    continue
                if m.HasSubstructMatch(query_mol):
                    matched_entries.append((lib.uniis[i], lib.terms[i], lib.smiles[i], None))
        else:
            query_fp = _morgan_fp(query_mol)
            sims = DataStructs.BulkTanimotoSimilarity(query_fp, lib.morgans)
            for i, sim in enumerate(sims):
                if sim >= threshold:
                    matched_entries.append((lib.uniis[i], lib.terms[i], lib.smiles[i], round(float(sim), 4)))
            matched_entries.sort(key=lambda item: item[3] or 0.0, reverse=True)

        if not matched_entries:
            return {
                "query_canonical_smiles": canonical_smiles,
                "input_format": parsed.get("fmt"),
                "match_type": match_type,
                "threshold": threshold if match_type == "similarity" else None,
                "library_size": lib.size,
                "matched_compounds_count": 0,
                "results": [],
                "hint": "Try lowering threshold (e.g. 0.5) or using match_type='substructure'.",
            }

        # Cap UNII lookup batch to top 80 matched compounds for speed
        top_entries = matched_entries[:80]
        entry_by_unii = {u: (term, smi, score) for u, term, smi, score in top_entries}
        unii_list = [u for u, _, _, _ in top_entries]

        ob_flags = _load_orange_book_flags(pg_conn)

        with pg_conn.cursor() as cur:
            cur.execute(
                """
                SELECT DISTINCT
                    m.unii,
                    s.set_id,
                    s.spl_id,
                    s.product_names,
                    s.generic_names,
                    s.appr_num,
                    s.market_categories,
                    s.epc,
                    s.revised_date,
                    s.is_rld,
                    s.is_rs
                FROM labeling.active_ingredients_map m
                JOIN labeling.sum_spl s ON s.spl_id = m.spl_id
                WHERE m.is_active = 1
                  AND s.is_latest = TRUE
                  AND m.unii = ANY(%s)
                """,
                (unii_list,),
            )
            label_rows = cur.fetchall()

        # Group best representative label per UNII (prefer RLD -> NDA/BLA -> Rx -> OTC)
        role_rank = {"RLD": 0, "BLA": 1, "NDA": 2, "ANDA": 3, "OTC": 4, "OTHER": 5}
        best_per_unii: Dict[str, List[Dict[str, Any]]] = {}

        for row in label_rows:
            unii = row["unii"] if isinstance(row, dict) else row[0]
            set_id = row["set_id"] if isinstance(row, dict) else row[1]
            spl_id = row["spl_id"] if isinstance(row, dict) else row[2]
            product_names = row["product_names"] if isinstance(row, dict) else row[3]
            generic_names = row["generic_names"] if isinstance(row, dict) else row[4]
            appr_num = row["appr_num"] if isinstance(row, dict) else row[5]
            market_cat = row["market_categories"] if isinstance(row, dict) else row[6]
            epc = row["epc"] if isinstance(row, dict) else row[7]
            revised_date = row["revised_date"] if isinstance(row, dict) else row[8]
            row_rld = bool(row["is_rld"] if isinstance(row, dict) else row[9])
            row_rs = bool(row["is_rs"] if isinstance(row, dict) else row[10])

            norm_no = _normalize_appl_digits(appr_num)
            ob_rld, ob_rs = ob_flags.get(norm_no, (False, False))
            is_rld = row_rld or ob_rld
            is_rs = row_rs or ob_rs
            role = _classify_role(is_rld, appr_num or "", market_cat or "")

            if rld_only and not _is_reference_product(is_rld, is_rs, appr_num or "", market_cat or ""):
                continue

            term, smi, score = entry_by_unii[unii]
            best_per_unii.setdefault(unii, []).append({
                "unii": unii,
                "preferred_term": term,
                "smiles": smi,
                "tanimoto_similarity": score,
                "set_id": set_id,
                "spl_id": spl_id,
                "product_names": product_names,
                "generic_names": generic_names,
                "application_number": appr_num,
                "market_categories": market_cat,
                "product_role": role,
                "is_rld": is_rld,
                "is_rs": is_rs,
                "epc": epc,
                "revised_date": revised_date,
                "deep_link": _label_deep_link(set_id),
                "_sort_key": (role_rank.get(role, 9), -(int(re.sub(r"[^0-9]", "", revised_date or "0")[:8] or 0))),
            })

        # Pick top representative label per matched UNII, preserving similarity order
        results: List[Dict[str, Any]] = []
        for unii, _, _, _ in top_entries:
            candidates = best_per_unii.get(unii)
            if not candidates:
                continue
            candidates.sort(key=lambda c: c["_sort_key"])
            chosen = dict(candidates[0])
            chosen.pop("_sort_key", None)
            chosen["total_matching_labels_for_unii"] = len(candidates)

            if include_sections:
                secs, src, err = _extract_sections_for_label(
                    chosen["set_id"],
                    include_sections,
                    spl_id=chosen.get("spl_id"),
                    max_chars_per_section=max_chars_per_section,
                )
                chosen["sections"] = secs
                if err:
                    chosen["sections_error"] = err

            results.append(chosen)
            if len(results) >= limit:
                break

        return {
            "query_canonical_smiles": canonical_smiles,
            "input_format": parsed.get("fmt"),
            "warning": parsed.get("warning"),
            "match_type": match_type,
            "threshold": threshold if match_type == "similarity" else None,
            "rld_only": rld_only,
            "data_source": "local_postgres",
            "library_size": lib.size,
            "matched_compounds_count": len(matched_entries),
            "returned_count": len(results),
            "results": results,
        }
    finally:
        pg_conn.close()


# ---------------------------------------------------------------------------
# Tool 2: audit_class_labeling
# ---------------------------------------------------------------------------

def handle_audit_class_labeling(args: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """
    Batch audit all reference products (RLD/NDA/BLA) belonging to an Established
    Pharmacologic Class (EPC), optionally extracting requested clinical sections
    (e.g. Boxed Warning, Warnings and Precautions) in one compact call.
    """
    epc_query = (args.get("epc") or "").strip()
    if not epc_query:
        return {"error": "epc (Established Pharmacologic Class name or keyword) is required."}

    rld_only = bool(args.get("rld_only", True))
    limit = max(1, min(int(args.get("limit", 15)), 30))
    max_chars_per_section = max(200, min(int(args.get("max_chars_per_section", 1200)), 4000))

    raw_sections = args.get("section_queries")
    if raw_sections is None:
        section_queries = ["Boxed Warning"]
    else:
        section_queries = [str(s).strip() for s in raw_sections if str(s).strip()]

    pg_conn = FDALabelDBService.get_postgres_connection()
    if pg_conn is None:
        return {"error": "PostgreSQL database is unavailable."}

    try:
        ob_flags = _load_orange_book_flags(pg_conn)
        like_pat = f"%{epc_query}%"

        with pg_conn.cursor() as cur:
            cur.execute(
                """
                SELECT DISTINCT
                    e.epc_term,
                    s.set_id,
                    s.spl_id,
                    s.product_names,
                    s.generic_names,
                    s.manufacturer,
                    s.appr_num,
                    s.market_categories,
                    s.revised_date,
                    s.is_rld,
                    s.is_rs
                FROM labeling.epc_map e
                JOIN labeling.sum_spl s ON s.spl_id = e.spl_id
                WHERE s.is_latest = TRUE
                  AND e.epc_term ILIKE %s
                """,
                (like_pat,),
            )
            rows = cur.fetchall()

        if not rows:
            # Fallback to substring match on sum_spl.epc in case epc_map didn't cover it
            with pg_conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        s.epc AS epc_term,
                        s.set_id,
                        s.spl_id,
                        s.product_names,
                        s.generic_names,
                        s.manufacturer,
                        s.appr_num,
                        s.market_categories,
                        s.revised_date,
                        s.is_rld,
                        s.is_rs
                    FROM labeling.sum_spl s
                    WHERE s.is_latest = TRUE
                      AND s.epc ILIKE %s
                    """,
                    (like_pat,),
                )
                rows = cur.fetchall()

        if not rows:
            return {
                "epc_query": epc_query,
                "matched_epc_classes": [],
                "total_products_in_class": 0,
                "returned_count": 0,
                "products": [],
                "hint": "No labels matched that EPC term. Try a broader substring such as 'Sodium-Glucose', 'GLP-1', or 'HMG-CoA'.",
            }

        matched_classes = sorted({
            (r["epc_term"] if isinstance(r, dict) else r[0])
            for r in rows
            if (r["epc_term"] if isinstance(r, dict) else r[0])
        })

        role_rank = {"RLD": 0, "BLA": 1, "NDA": 2, "ANDA": 3, "OTC": 4, "OTHER": 5}
        # Deduplicate by normalized application_number (or set_id when no application number)
        deduped: Dict[str, Dict[str, Any]] = {}

        for r in rows:
            epc_term = r["epc_term"] if isinstance(r, dict) else r[0]
            set_id = r["set_id"] if isinstance(r, dict) else r[1]
            spl_id = r["spl_id"] if isinstance(r, dict) else r[2]
            product_names = r["product_names"] if isinstance(r, dict) else r[3]
            generic_names = r["generic_names"] if isinstance(r, dict) else r[4]
            manufacturer = r["manufacturer"] if isinstance(r, dict) else r[5]
            appr_num = r["appr_num"] if isinstance(r, dict) else r[6]
            market_cat = r["market_categories"] if isinstance(r, dict) else r[7]
            revised_date = r["revised_date"] if isinstance(r, dict) else r[8]
            row_rld = bool(r["is_rld"] if isinstance(r, dict) else r[9])
            row_rs = bool(r["is_rs"] if isinstance(r, dict) else r[10])

            norm_no = _normalize_appl_digits(appr_num)
            ob_rld, ob_rs = ob_flags.get(norm_no, (False, False))
            is_rld = row_rld or ob_rld
            is_rs = row_rs or ob_rs
            role = _classify_role(is_rld, appr_num or "", market_cat or "")

            if rld_only and not _is_reference_product(is_rld, is_rs, appr_num or "", market_cat or ""):
                continue

            dedup_key = norm_no or set_id
            rev_int = int(re.sub(r"[^0-9]", "", revised_date or "0")[:8] or 0)
            sort_key = (role_rank.get(role, 9), -rev_int, (product_names or "").lower())

            existing = deduped.get(dedup_key)
            if existing is None or sort_key < existing["_sort_key"]:
                deduped[dedup_key] = {
                    "set_id": set_id,
                    "spl_id": spl_id,
                    "product_names": product_names,
                    "generic_names": generic_names,
                    "manufacturer": manufacturer,
                    "application_number": appr_num,
                    "market_categories": market_cat,
                    "product_role": role,
                    "is_rld": is_rld,
                    "is_rs": is_rs,
                    "epc": epc_term,
                    "revised_date": revised_date,
                    "deep_link": _label_deep_link(set_id),
                    "_sort_key": sort_key,
                }

        ordered = sorted(deduped.values(), key=lambda x: x["_sort_key"])
        total_products = len(ordered)
        selected = ordered[:limit]

        section_summary: Dict[str, Dict[str, int]] = {
            q: {"present": 0, "absent": 0} for q in section_queries
        }

        products_out: List[Dict[str, Any]] = []
        for item in selected:
            prod = dict(item)
            prod.pop("_sort_key", None)

            if section_queries:
                secs, source, err = _extract_sections_for_label(
                    prod["set_id"],
                    section_queries,
                    spl_id=prod.get("spl_id"),
                    max_chars_per_section=max_chars_per_section,
                )
                prod["xml_source"] = source
                if err:
                    prod["sections_error"] = err
                prod["sections"] = secs

                matched_queries = {s["matched_query"] for s in secs}
                prod["section_presence"] = {q: (q in matched_queries) for q in section_queries}
                for q in section_queries:
                    if q in matched_queries:
                        section_summary[q]["present"] += 1
                    else:
                        section_summary[q]["absent"] += 1

            products_out.append(prod)

        return {
            "epc_query": epc_query,
            "matched_epc_classes": matched_classes[:20],
            "rld_only": rld_only,
            "total_products_in_class": total_products,
            "returned_count": len(products_out),
            "section_queries": section_queries,
            "section_presence_summary": section_summary if section_queries else None,
            "products": products_out,
        }
    finally:
        pg_conn.close()


# ---------------------------------------------------------------------------
# Tool 3: search_within_labels
# ---------------------------------------------------------------------------

def handle_search_within_labels(args: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """
    Server-side grep across local/Oracle SPL XML clinical text for a keyword or regex
    within explicit set_ids, an EPC class, or a drug_name. Returns compact snippets
    with section titles, LOINC codes, and match counts.
    """
    query = (args.get("query") or "").strip()
    if not query:
        return {"error": "query (keyword, phrase, or regex pattern) is required."}

    set_ids = [str(s).strip() for s in (args.get("set_ids") or []) if str(s).strip()]
    epc = (args.get("epc") or "").strip()
    drug_name = (args.get("drug_name") or "").strip()

    if not set_ids and not epc and not drug_name:
        return {
            "error": "Provide at least one target scope: set_ids, epc, or drug_name."
        }

    is_regex = bool(args.get("is_regex", False))
    rld_only = bool(args.get("rld_only", True))
    try:
        max_labels = max(1, min(int(args.get("max_labels", 20)), 50))
        max_snippets = max(1, min(int(args.get("max_snippets_per_label", 3)), 10))
    except (TypeError, ValueError):
        return {"error": "max_labels and max_snippets_per_label must be integers."}
    section_queries = [
        str(s).strip() for s in (args.get("section_queries") or []) if str(s).strip()
    ]

    if is_regex:
        regex_err = _validate_safe_regex(query)
        if regex_err:
            return {"error": regex_err}
    elif len(query) > MAX_PLAIN_QUERY_LEN:
        return {"error": f"Query exceeds maximum length ({MAX_PLAIN_QUERY_LEN} characters)."}

    try:
        pattern = re.compile(query if is_regex else re.escape(query), re.IGNORECASE)
    except re.error as exc:
        return {"error": f"Invalid regex pattern: {exc}"}

    pg_conn = FDALabelDBService.get_postgres_connection()
    if pg_conn is None:
        return {"error": "PostgreSQL database is unavailable."}

    try:
        ob_flags = _load_orange_book_flags(pg_conn)
        candidates: List[Dict[str, Any]] = []

        if set_ids:
            with pg_conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT set_id, spl_id, product_names, generic_names, appr_num,
                           market_categories, epc, revised_date, is_rld, is_rs
                    FROM labeling.sum_spl
                    WHERE is_latest = TRUE AND set_id = ANY(%s)
                    """,
                    (set_ids[:max_labels],),
                )
                found_by_set = {
                    (r["set_id"] if isinstance(r, dict) else r[0]): r
                    for r in cur.fetchall()
                }
            for sid in set_ids[:max_labels]:
                r = found_by_set.get(sid)
                if r:
                    appr_num = r["appr_num"] if isinstance(r, dict) else r[4]
                    market_cat = r["market_categories"] if isinstance(r, dict) else r[5]
                    norm_no = _normalize_appl_digits(appr_num)
                    ob_rld, ob_rs = ob_flags.get(norm_no, (False, False))
                    is_rld = bool(r["is_rld"] if isinstance(r, dict) else r[8]) or ob_rld
                    candidates.append({
                        "set_id": sid,
                        "spl_id": r["spl_id"] if isinstance(r, dict) else r[1],
                        "product_names": r["product_names"] if isinstance(r, dict) else r[2],
                        "generic_names": r["generic_names"] if isinstance(r, dict) else r[3],
                        "application_number": appr_num,
                        "product_role": _classify_role(is_rld, appr_num or "", market_cat or ""),
                        "is_rld": is_rld,
                        "revised_date": r["revised_date"] if isinstance(r, dict) else r[7],
                    })
                else:
                    candidates.append({"set_id": sid, "spl_id": None})
        else:
            # Resolve scope via epc and/or drug_name
            where_clauses = ["s.is_latest = TRUE"]
            params: List[Any] = []
            joins = ""

            if epc:
                joins = "JOIN labeling.epc_map e ON e.spl_id = s.spl_id"
                where_clauses.append("e.epc_term ILIKE %s")
                params.append(f"%{epc}%")
            if drug_name:
                where_clauses.append(
                    "(s.product_names ILIKE %s OR s.generic_names ILIKE %s OR s.active_ingredients ILIKE %s)"
                )
                pat = f"%{drug_name}%"
                params.extend([pat, pat, pat])

            sql = f"""
                SELECT DISTINCT
                    s.set_id, s.spl_id, s.product_names, s.generic_names, s.appr_num,
                    s.market_categories, s.epc, s.revised_date, s.is_rld, s.is_rs
                FROM labeling.sum_spl s
                {joins}
                WHERE {' AND '.join(where_clauses)}
                LIMIT 500
            """
            with pg_conn.cursor() as cur:
                cur.execute(sql, tuple(params))
                rows = cur.fetchall()

            role_rank = {"RLD": 0, "BLA": 1, "NDA": 2, "ANDA": 3, "OTC": 4, "OTHER": 5}
            deduped: Dict[str, Dict[str, Any]] = {}
            for r in rows:
                sid = r["set_id"] if isinstance(r, dict) else r[0]
                spl_id = r["spl_id"] if isinstance(r, dict) else r[1]
                product_names = r["product_names"] if isinstance(r, dict) else r[2]
                generic_names = r["generic_names"] if isinstance(r, dict) else r[3]
                appr_num = r["appr_num"] if isinstance(r, dict) else r[4]
                market_cat = r["market_categories"] if isinstance(r, dict) else r[5]
                revised_date = r["revised_date"] if isinstance(r, dict) else r[7]
                row_rld = bool(r["is_rld"] if isinstance(r, dict) else r[8])
                row_rs = bool(r["is_rs"] if isinstance(r, dict) else r[9])

                norm_no = _normalize_appl_digits(appr_num)
                ob_rld, ob_rs = ob_flags.get(norm_no, (False, False))
                is_rld = row_rld or ob_rld
                is_rs = row_rs or ob_rs
                role = _classify_role(is_rld, appr_num or "", market_cat or "")

                if rld_only and not _is_reference_product(is_rld, is_rs, appr_num or "", market_cat or ""):
                    continue

                dedup_key = norm_no or sid
                rev_int = int(re.sub(r"[^0-9]", "", revised_date or "0")[:8] or 0)
                sort_key = (role_rank.get(role, 9), -rev_int, (product_names or "").lower())
                if dedup_key not in deduped or sort_key < deduped[dedup_key]["_sort_key"]:
                    deduped[dedup_key] = {
                        "set_id": sid,
                        "spl_id": spl_id,
                        "product_names": product_names,
                        "generic_names": generic_names,
                        "application_number": appr_num,
                        "product_role": role,
                        "is_rld": is_rld,
                        "revised_date": revised_date,
                        "_sort_key": sort_key,
                    }

            ordered = sorted(deduped.values(), key=lambda x: x["_sort_key"])[:max_labels]
            for item in ordered:
                item.pop("_sort_key", None)
                candidates.append(item)

        scanned_count = 0
        unreadable_count = 0
        truncated_by_timeout = False
        scan_deadline = time.monotonic() + MAX_LABEL_SCAN_SECONDS
        matches_out: List[Dict[str, Any]] = []

        for cand in candidates:
            if time.monotonic() > scan_deadline:
                truncated_by_timeout = True
                break
            sid = cand["set_id"]
            xml_content, source = FDALabelDBService.resolve_spl_xml(sid, spl_id=cand.get("spl_id"))
            if not xml_content:
                unreadable_count += 1
                continue
            try:
                sections = _parse_spl_sections(xml_content)
            except ET.ParseError:
                unreadable_count += 1
                continue

            scanned_count += 1
            if section_queries:
                sections = [
                    s for s in sections
                    if any(_section_matches_query(s, q, include_parent=True) for q in section_queries)
                ]

            label_hits: List[Dict[str, Any]] = []
            total_hit_count = 0
            for sec in sections:
                text = sec["text"]
                if not text:
                    continue
                found = list(pattern.finditer(text))
                if not found:
                    continue
                total_hit_count += len(found)
                if len(label_hits) < max_snippets:
                    snippets = []
                    for m in found[: max(1, max_snippets - len(label_hits))]:
                        start = max(0, m.start() - 110)
                        end = min(len(text), m.end() + 130)
                        prefix = "..." if start > 0 else ""
                        suffix = "..." if end < len(text) else ""
                        snippets.append(f"{prefix}{text[start:end].strip()}{suffix}")
                    hit_item: Dict[str, Any] = {
                        "section_code": sec["code"] or sec.get("parent_code", ""),
                        "section_title": sec["title"],
                        "match_count": len(found),
                        "snippets": snippets,
                    }
                    if sec.get("parent_title"):
                        hit_item["parent_section"] = sec["parent_title"]
                    label_hits.append(hit_item)

            if label_hits:
                matches_out.append({
                    "set_id": sid,
                    "spl_id": cand.get("spl_id"),
                    "product_names": cand.get("product_names"),
                    "generic_names": cand.get("generic_names"),
                    "application_number": cand.get("application_number"),
                    "product_role": cand.get("product_role"),
                    "is_rld": cand.get("is_rld"),
                    "revised_date": cand.get("revised_date"),
                    "xml_source": source,
                    "total_matches": total_hit_count,
                    "deep_link": _label_deep_link(sid),
                    "section_hits": label_hits,
                })

        matches_out.sort(key=lambda x: x["total_matches"], reverse=True)

        return {
            "query": query,
            "is_regex": is_regex,
            "scope": {
                "set_ids_count": len(set_ids),
                "epc": epc or None,
                "drug_name": drug_name or None,
                "rld_only": rld_only if not set_ids else None,
                "section_queries": section_queries or None,
            },
            "scanned_labels": scanned_count,
            "matched_labels": len(matches_out),
            "unreadable_labels": unreadable_count,
            "truncated_by_timeout": truncated_by_timeout,
            "matches": matches_out,
        }
    finally:
        pg_conn.close()
