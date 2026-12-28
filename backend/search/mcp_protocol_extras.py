"""
MCP 2025-06-18 protocol extensions for askFDALabel:
- Server instructions for external MCP clients
- Expert regulatory workflow prompts (prompts/list, prompts/get)
- Addressable regulatory resources & URI templates (resources/list,
  resources/templates/list, resources/read)
- Per-tool MCP annotations (readOnlyHint, idempotentHint, openWorldHint)
"""

from __future__ import annotations

import json
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

from dashboard.services.fdalabel_db import FDALabelDBService
from search.mcp_advanced_tools import (
    SECTION_LOINC_ALIASES,
    handle_audit_class_labeling,
)
from search.mcp_tools import DEFAULT_REGISTRY


# ---------------------------------------------------------------------------
# Server Instructions (returned in `initialize`)
# ---------------------------------------------------------------------------

MCP_SERVER_INSTRUCTIONS = (
    "askFDALabel is an authoritative FDA drug labeling, Orange Book, pharmacologic class (EPC), "
    "chemical structure (RDKit), toxicology (DILI/DrugTox), and FAERS intelligence server.\n"
    "Follow these rules when answering regulatory or clinical questions:\n"
    "1. Prefer Reference Listed Drugs (RLD) / NDA / BLA reference labels over generic ANDA copies "
    "unless the user specifically asks about generics.\n"
    "2. For class-wide comparisons, use `audit_class_labeling` instead of looping over individual "
    "labels. For keyword/adverse-event scanning across multiple labels, use `search_within_labels`.\n"
    "3. For chemical structures (SMILES/InChI/InChIKey), use `search_by_structure` to find similar "
    "FDA-approved reference drugs and optionally extract their warning sections in the same call.\n"
    "4. Always cite provenance in your final answer: `product_names`, `application_number`, "
    "`set_id`, `revised_date`, and whether the product is an RLD."
)


# ---------------------------------------------------------------------------
# Per-tool Annotations
# ---------------------------------------------------------------------------

_OPEN_WORLD_TOOLS = {
    "query_faers_signals",  # Queries external openFDA FAERS API
}


def get_tool_annotations(tool_name: str) -> Dict[str, Any]:
    return {
        "readOnlyHint": True,
        "idempotentHint": True,
        "destructiveHint": False,
        "openWorldHint": tool_name in _OPEN_WORLD_TOOLS,
    }


# ---------------------------------------------------------------------------
# Prompts (prompts/list, prompts/get)
# ---------------------------------------------------------------------------

PROMPTS_CATALOG: List[Dict[str, Any]] = [
    {
        "name": "class-safety-audit",
        "title": "Pharmacologic Class Safety Audit",
        "description": (
            "Audit Boxed Warnings, Warnings and Precautions, and a specific safety topic "
            "across all FDA reference products (RLD/NDA/BLA) in an Established Pharmacologic Class (EPC)."
        ),
        "arguments": [
            {
                "name": "epc",
                "description": "EPC class name or keyword, e.g. 'Sodium-Glucose Cotransporter 2' or 'GLP-1'.",
                "required": True,
            },
            {
                "name": "safety_topic",
                "description": "Optional adverse event or keyword to scan inside warnings, e.g. 'ketoacidosis' or 'pancreatitis'.",
                "required": False,
            },
        ],
    },
    {
        "name": "structure-to-safety-profile",
        "title": "Structure-to-Safety Early Warning Profile",
        "description": (
            "Given a candidate molecule (SMILES, InChI, or InChIKey), find structurally similar "
            "FDA-approved reference drugs via RDKit, inspect their Warnings & Boxed Warnings, and "
            "cross-check DILI toxicity and FAERS signals."
        ),
        "arguments": [
            {
                "name": "structure",
                "description": "Query molecule as SMILES, InChI, or InChIKey.",
                "required": True,
            },
            {
                "name": "threshold",
                "description": "Optional Tanimoto similarity threshold (default 0.5).",
                "required": False,
            },
        ],
    },
    {
        "name": "label-revision-review",
        "title": "FDA Labeling Revision Diff Review",
        "description": (
            "Locate the RLD label for a drug, retrieve its historical SPL versions, and produce "
            "a regulatory diff summary comparing the latest version against the previous version."
        ),
        "arguments": [
            {
                "name": "drug_name",
                "description": "Brand or generic drug name, e.g. 'Jardiance' or 'Ozempic'.",
                "required": True,
            },
            {
                "name": "focus_sections",
                "description": "Optional comma-separated sections to focus on, e.g. 'Boxed Warning, Warnings and Precautions'.",
                "required": False,
            },
        ],
    },
    {
        "name": "generic-vs-rld-check",
        "title": "Generic vs. RLD Labeling Consistency Check",
        "description": (
            "Identify the FDA Orange Book Reference Listed Drug (RLD) and approved generics for a "
            "drug, then compare a generic label against the RLD for discrepancies in key safety sections."
        ),
        "arguments": [
            {
                "name": "drug_name",
                "description": "Active ingredient or brand name, e.g. 'metformin' or 'atorvastatin'.",
                "required": True,
            },
            {
                "name": "section_queries",
                "description": "Optional comma-separated sections to compare (default: Boxed Warning, Contraindications, Warnings and Precautions).",
                "required": False,
            },
        ],
    },
]


def list_prompts() -> List[Dict[str, Any]]:
    return PROMPTS_CATALOG


def get_prompt(name: str, arguments: Optional[Dict[str, Any]] = None) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    args = arguments or {}
    if name == "class-safety-audit":
        epc = str(args.get("epc") or "").strip()
        if not epc:
            return None, "Missing required prompt argument: epc"
        topic = str(args.get("safety_topic") or "").strip()
        step2 = (
            f"2. Call `search_within_labels` with `epc='{epc}'`, `query='{topic}'`, "
            f"`section_queries=['Boxed Warning', 'Warnings and Precautions', 'Adverse Reactions']`, `rld_only=true`.\n"
            if topic
            else "2. Identify the major shared vs. product-specific safety warnings across the class.\n"
        )
        text = (
            f"Conduct a regulatory class-wide labeling safety audit for EPC class: **{epc}**.\n\n"
            f"Steps:\n"
            f"1. Call `audit_class_labeling` with `epc='{epc}'`, "
            f"`section_queries=['Boxed Warning', 'Warnings and Precautions']`, `rld_only=true`.\n"
            f"{step2}"
            f"3. Present a structured comparison table (Product, Application Number, RLD status, "
            f"Boxed Warning present/summary, key Warnings differences"
            f"{f', {topic} language' if topic else ''}), citing `set_id` and `revised_date` for each drug."
        )
        return {
            "description": f"Class-wide FDA labeling safety audit for {epc}",
            "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
        }, None

    if name == "structure-to-safety-profile":
        structure = str(args.get("structure") or "").strip()
        if not structure:
            return None, "Missing required prompt argument: structure"
        threshold = str(args.get("threshold") or "0.5").strip()
        text = (
            f"Build an early safety & regulatory read-across profile for candidate molecule:\n"
            f"`{structure}`\n\n"
            f"Steps:\n"
            f"1. Call `search_by_structure` with `structure='{structure}'`, `match_type='similarity'`, "
            f"`threshold={threshold}`, `rld_only=true`, "
            f"`include_sections=['Boxed Warning', 'Warnings and Precautions']`, `limit=8`.\n"
            f"2. For the top 3 most similar FDA-approved drugs, call `query_drugtox` (check DILI/toxicity) "
            f"and `query_faers_signals` (check top post-marketing adverse events).\n"
            f"3. Synthesize: (a) closest approved structural analogs with Tanimoto scores and EPC classes, "
            f"(b) recurring Boxed Warnings / class warnings to watch for, (c) DILI & FAERS risk signals, "
            f"with full `set_id` and `application_number` citations."
        )
        return {
            "description": "Structure-to-safety read-across profile via RDKit + FDA labels",
            "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
        }, None

    if name == "label-revision-review":
        drug_name = str(args.get("drug_name") or "").strip()
        if not drug_name:
            return None, "Missing required prompt argument: drug_name"
        focus = str(args.get("focus_sections") or "Boxed Warning, Indications, Warnings and Precautions, Adverse Reactions").strip()
        text = (
            f"Review recent FDA labeling revisions for **{drug_name}**.\n\n"
            f"Steps:\n"
            f"1. Call `search_labels` with `drug_name='{drug_name}'`, `rld_only=true` to identify the RLD `set_id` and `application_number`.\n"
            f"2. Call `get_label_history` using that `set_id` (and `application_number`) to inspect revision dates and versions.\n"
            f"3. If at least two versions are available, call `compare_labels` between the previous and latest versions focusing on: {focus}.\n"
            f"4. Summarize clinically and regulatorily notable additions, removals, or wording changes with version numbers and effective dates."
        )
        return {
            "description": f"FDA labeling revision diff review for {drug_name}",
            "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
        }, None

    if name == "generic-vs-rld-check":
        drug_name = str(args.get("drug_name") or "").strip()
        if not drug_name:
            return None, "Missing required prompt argument: drug_name"
        sections = str(args.get("section_queries") or "Boxed Warning, Contraindications, Warnings and Precautions").strip()
        text = (
            f"Check labeling alignment between the FDA Reference Listed Drug (RLD) and generic products for **{drug_name}**.\n\n"
            f"Steps:\n"
            f"1. Call `query_orange_book` with `query='{drug_name}'` to identify the official RLD/RS application number and approved ANDAs.\n"
            f"2. Call `search_labels` with `drug_name='{drug_name}'`, `rld_only=false`, `limit=10` to find the RLD `set_id` and a representative ANDA `set_id`.\n"
            f"3. Call `compare_labels` with the RLD as `set_id_a` and the generic as `set_id_b`, focusing on: {sections}.\n"
            f"4. Report any substantive safety-section divergences, outdated revision dates, or missing warnings."
        )
        return {
            "description": f"Generic vs. RLD labeling alignment check for {drug_name}",
            "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
        }, None

    return None, f"Unknown prompt: {name}"


# ---------------------------------------------------------------------------
# Resources & Resource Templates (resources/list, resources/templates/list, resources/read)
# ---------------------------------------------------------------------------

STATIC_RESOURCES: List[Dict[str, Any]] = [
    {
        "uri": "fdalabel://catalog/stats",
        "name": "Database Coverage & Catalog Statistics",
        "description": (
            "Live counts of indexed FDA SPL labels (total, latest, EPC-mapped), Orange Book "
            "records, and UNII chemical structures available on this askFDALabel instance."
        ),
        "mimeType": "application/json",
    },
    {
        "uri": "fdalabel://catalog/loinc-sections",
        "name": "FDA SPL LOINC Section Reference",
        "description": (
            "Canonical mapping of clinical SPL section names to HL7 LOINC codes supported by "
            "read_label_sections, audit_class_labeling, and search_within_labels."
        ),
        "mimeType": "application/json",
    },
]

RESOURCE_TEMPLATES: List[Dict[str, Any]] = [
    {
        "uriTemplate": "fdalabel://spl/{set_id}/toc",
        "name": "SPL Label Table of Contents",
        "description": "Table of contents (LOINC codes, section titles, character lengths) for a specific SPL set_id.",
        "mimeType": "application/json",
    },
    {
        "uriTemplate": "fdalabel://spl/{set_id}/section/{section}",
        "name": "SPL Label Clinical Section",
        "description": "Extracted plain-text content for a specific section title or LOINC code (e.g. 'Boxed Warning' or '34066-1') of a label.",
        "mimeType": "application/json",
    },
    {
        "uriTemplate": "fdalabel://orangebook/{appl_no}",
        "name": "Orange Book Application Profile",
        "description": "FDA Orange Book records (RLD/RS flags, TE codes, strengths, marketing status) for an application number.",
        "mimeType": "application/json",
    },
    {
        "uriTemplate": "fdalabel://epc/{epc}/rlds",
        "name": "EPC Class Reference Products (RLDs)",
        "description": "Deduplicated list of FDA reference products (RLD/NDA/BLA) belonging to an Established Pharmacologic Class.",
        "mimeType": "application/json",
    },
]


def list_resources() -> List[Dict[str, Any]]:
    return STATIC_RESOURCES


def list_resource_templates() -> List[Dict[str, Any]]:
    return RESOURCE_TEMPLATES


def _read_catalog_stats() -> Dict[str, Any]:
    conn = FDALabelDBService.get_postgres_connection()
    if conn is None:
        return {"error": "PostgreSQL database is unavailable."}
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT
                    (SELECT count(*) FROM labeling.sum_spl) AS sum_spl_total,
                    (SELECT count(*) FROM labeling.sum_spl WHERE is_latest) AS sum_spl_latest,
                    (SELECT count(*) FROM labeling.sum_spl WHERE epc IS NOT NULL AND epc <> '') AS sum_spl_with_epc,
                    (SELECT count(*) FROM labeling.active_ingredients_map) AS active_ingredients_map,
                    (SELECT count(*) FROM labeling.epc_map) AS epc_map,
                    (SELECT count(*) FROM public.orange_book) AS orange_book
            """)
            row = cur.fetchone()
            stats = dict(row) if isinstance(row, dict) else {
                "sum_spl_total": row[0],
                "sum_spl_latest": row[1],
                "sum_spl_with_epc": row[2],
                "active_ingredients_map": row[3],
                "epc_map": row[4],
                "orange_book": row[5],
            }
            try:
                cur.execute("SELECT count(*) AS cnt FROM labeling.unii_chem_struct")
                u_row = cur.fetchone()
                stats["unii_chem_struct"] = u_row["cnt"] if isinstance(u_row, dict) else u_row[0]
            except Exception:
                stats["unii_chem_struct"] = 0
        return stats
    finally:
        conn.close()


def read_resource(uri: str, user: Any) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Resolve a fdalabel:// resource URI into MCP contents array item."""
    if not uri or not uri.startswith("fdalabel://"):
        return None, f"Unsupported resource URI scheme: {uri}"

    parsed = urllib.parse.urlsplit(uri)
    host = (parsed.netloc or "").lower()
    parts = [urllib.parse.unquote(p) for p in parsed.path.strip("/").split("/") if p]

    payload: Any = None

    if host == "catalog" and parts == ["stats"]:
        payload = _read_catalog_stats()
    elif host == "catalog" and parts == ["loinc-sections"]:
        payload = {
            "description": "Canonical SPL section aliases to HL7 LOINC codes",
            "sections": {k: list(v) for k, v in SECTION_LOINC_ALIASES.items()},
        }
    elif host == "spl" and len(parts) == 2 and parts[1] == "toc":
        set_id = parts[0]
        payload = DEFAULT_REGISTRY.call("read_label_sections", {"set_id": set_id, "mode": "toc"}, user)
    elif host == "spl" and len(parts) == 3 and parts[1] == "section":
        set_id, section = parts[0], parts[2]
        payload = DEFAULT_REGISTRY.call(
            "read_label_sections",
            {"set_id": set_id, "mode": "sections", "section_queries": [section]},
            user,
        )
    elif host == "orangebook" and len(parts) == 1:
        appl_no = parts[0]
        payload = DEFAULT_REGISTRY.call(
            "query_orange_book",
            {"query": appl_no, "include_discontinued": True, "limit": 30},
            user,
        )
    elif host == "epc" and len(parts) == 2 and parts[1] == "rlds":
        epc = parts[0]
        payload = handle_audit_class_labeling(
            {"epc": epc, "section_queries": [], "rld_only": True, "limit": 30},
            user,
        )
    else:
        return None, f"Resource not found: {uri}"

    return {
        "contents": [
            {
                "uri": uri,
                "mimeType": "application/json",
                "text": json.dumps(payload, ensure_ascii=False, indent=2, default=str),
            }
        ]
    }, None
