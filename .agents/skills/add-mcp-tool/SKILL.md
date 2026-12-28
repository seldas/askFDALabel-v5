---
name: add-mcp-tool
description: Add or extend MCP v2.0 tools, prompts, or resources on /api/mcp and wire them into Label Copilot (agent_loop.py) and MCP Playground safely.
---

# Add or Extend an MCP v2.0 Tool / Prompt / Resource

## 1. Where Things Live (`backend/search/`)

- `mcp_tools.py` — Core tool handlers + `DEFAULT_REGISTRY` (`build_default_registry()`).
- `mcp_advanced_tools.py` — Heavy analytical tools (`search_by_structure`, `audit_class_labeling`, `search_within_labels`), SPL LOINC section parsing, and ReDoS/timeout guards.
- `mcp_protocol_extras.py` — `MCP_SERVER_INSTRUCTIONS`, per-tool annotations (`_OPEN_WORLD_TOOLS`), workflow prompts (`PROMPTS_CATALOG`, `get_prompt()`), and `fdalabel://` resources (`RESOURCES_CATALOG`, `read_resource()`).
- `mcp_server.py` — Streamable HTTP JSON-RPC 2.0 endpoint (`/api/mcp`).
- `agent_loop.py` — Label Copilot prompt (`SYSTEM_PROMPT`), `_friendly_status()`, and `_summarize_tool_result()`.
- `frontend/app/management/McpPlaygroundPanel.tsx` — Sample payloads (`TOOL_SAMPLE_ARGS`, `SAMPLE_RESOURCE_URIS`).

## 2. Implementation Checklist

1. **Implement handler** returning a compact JSON-serializable `dict` (return `{"error": "..."}` on validation failure; never leak tracebacks).
2. **Enforce domain & safety rules:**
   - Prioritize Reference Listed Drugs (RLD) / NDA / BLA over generic ANDAs by default (`rld_only: True`).
   - Bound all limits (`limit`, `max_labels`, `max_chars_per_section`) and validate numeric inputs cleanly.
   - If accepting regex input, validate via `_validate_safe_regex()` and enforce a scan time budget (`time.monotonic() > deadline`).
   - Build deep links with `_label_deep_link()` (reads `NEXT_PUBLIC_APP_BASE`; never hardcode `/fdalabel-v3`).
   - If the tool calls an external network API, add its name to `_OPEN_WORLD_TOOLS` in `mcp_protocol_extras.py`.
3. **Register tool** in `build_default_registry()` (`mcp_tools.py`) with a strict JSON Schema `input_schema`.
4. **Update Copilot (`agent_loop.py`):** Add selection guidance to `SYSTEM_PROMPT`, a status message in `_friendly_status()`, and a compact summary case in `_summarize_tool_result()`.
5. **Update Playground (`McpPlaygroundPanel.tsx`):** Add a realistic example to `TOOL_SAMPLE_ARGS` (or `SAMPLE_RESOURCE_URIS`).

## 3. Verification

```bash
python3 -m py_compile backend/search/mcp_tools.py backend/search/mcp_advanced_tools.py backend/search/mcp_protocol_extras.py backend/search/mcp_server.py backend/search/agent_loop.py

docker exec fdalabel-v3-backend python -c "
from search.mcp_tools import DEFAULT_REGISTRY
print('Registered MCP tools:', sorted(t.name for t in DEFAULT_REGISTRY._tools.values()))
"

docker exec fdalabel-v3-frontend npm run lint
```
