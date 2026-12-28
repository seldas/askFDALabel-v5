"""Lightweight Streamable HTTP MCP endpoint (/api/mcp) reusing LabelChat tools."""

import json
import logging
import time
from typing import Any, Dict, List, Optional, Tuple
from flask import Blueprint, Response, jsonify, request
from flask_login import current_user

from api_service.blueprint import _extract_api_user
from dashboard.services.feature_gates import is_allowed
from search.mcp_protocol_extras import (
    MCP_SERVER_INSTRUCTIONS,
    get_prompt,
    get_tool_annotations,
    list_prompts,
    list_resource_templates,
    list_resources,
    read_resource,
)
from search.mcp_tools import DEFAULT_REGISTRY

mcp_bp = Blueprint("mcp", __name__)
logger = logging.getLogger(__name__)

SUPPORTED_PROTOCOL_VERSIONS = (
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)
DEFAULT_PROTOCOL_VERSION = "2025-06-18"


def _jsonrpc_result(req_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(req_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _negotiate_protocol_version(requested: Optional[str]) -> str:
    if requested and requested in SUPPORTED_PROTOCOL_VERSIONS:
        return requested
    return DEFAULT_PROTOCOL_VERSION


def _handle_single_message(msg: Any, user: Any) -> Tuple[Optional[Dict[str, Any]], int]:
    """Process one JSON-RPC 2.0 request or notification."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        return _jsonrpc_error(None, -32600, "Invalid JSON-RPC 2.0 request."), 400

    method = msg["method"]
    req_id = msg.get("id")
    params = msg.get("params") or {}

    # Notifications have no id and require no JSON-RPC body.
    if req_id is None or method.startswith("notifications/"):
        return None, 202

    if method == "initialize":
        proto = _negotiate_protocol_version(params.get("protocolVersion"))
        return (
            _jsonrpc_result(
                req_id,
                {
                    "protocolVersion": proto,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "prompts": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False},
                    },
                    "serverInfo": {"name": "askFDALabel", "version": "2.0.0"},
                    "instructions": MCP_SERVER_INSTRUCTIONS,
                },
            ),
            200,
        )

    if method == "ping":
        return _jsonrpc_result(req_id, {}), 200

    if method == "tools/list":
        tools = [
            {
                "name": tool.name,
                "description": tool.description,
                "inputSchema": tool.input_schema,
                "annotations": get_tool_annotations(tool.name),
            }
            for tool in DEFAULT_REGISTRY.available_tools(user)
        ]
        return _jsonrpc_result(req_id, {"tools": tools}), 200

    if method == "tools/call":
        if not isinstance(params, dict) or not params.get("name"):
            return _jsonrpc_error(req_id, -32602, "Missing required parameter: name."), 200
        tool_name = str(params["name"])
        tool_args = params.get("arguments") or {}
        if not isinstance(tool_args, dict):
            return _jsonrpc_error(req_id, -32602, "Tool arguments must be an object."), 200

        t0 = time.monotonic()
        output = DEFAULT_REGISTRY.call(tool_name, tool_args, user)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        is_error = isinstance(output, dict) and bool(output.get("error"))
        logger.info(
            "MCP tools/call user=%s tool=%s is_error=%s elapsed_ms=%d",
            getattr(user, "username", getattr(user, "id", "?")),
            tool_name,
            is_error,
            elapsed_ms,
        )
        result_payload: Dict[str, Any] = {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(output, ensure_ascii=False, indent=2, default=str),
                }
            ],
            "isError": is_error,
        }
        if isinstance(output, dict):
            result_payload["structuredContent"] = json.loads(
                json.dumps(output, ensure_ascii=False, default=str)
            )
        return _jsonrpc_result(req_id, result_payload), 200

    if method == "prompts/list":
        return _jsonrpc_result(req_id, {"prompts": list_prompts()}), 200

    if method == "prompts/get":
        if not isinstance(params, dict) or not params.get("name"):
            return _jsonrpc_error(req_id, -32602, "Missing required parameter: name."), 200
        prompt_result, err = get_prompt(str(params["name"]), params.get("arguments"))
        if err:
            return _jsonrpc_error(req_id, -32602, err), 200
        return _jsonrpc_result(req_id, prompt_result), 200

    if method == "resources/list":
        return _jsonrpc_result(req_id, {"resources": list_resources()}), 200

    if method == "resources/templates/list":
        return _jsonrpc_result(req_id, {"resourceTemplates": list_resource_templates()}), 200

    if method == "resources/read":
        if not isinstance(params, dict) or not params.get("uri"):
            return _jsonrpc_error(req_id, -32602, "Missing required parameter: uri."), 200
        res_result, err = read_resource(str(params["uri"]), user)
        if err:
            return _jsonrpc_error(req_id, -32002, err), 200
        return _jsonrpc_result(req_id, res_result), 200

    return _jsonrpc_error(req_id, -32601, f"Method not found: {method}"), 200


@mcp_bp.route("", methods=["GET", "POST"])
@mcp_bp.route("/", methods=["GET", "POST"])
def mcp_endpoint():
    """Stateless Streamable HTTP MCP endpoint authenticated by user API key."""
    if request.method == "GET":
        if "text/event-stream" in request.headers.get("Accept", ""):
            return Response(status=405)
        return jsonify({
            "name": "askFDALabel MCP",
            "version": "2.0.0",
            "protocolVersion": DEFAULT_PROTOCOL_VERSION,
            "capabilities": ["tools", "prompts", "resources"],
            "transport": "streamable-http",
            "status": "ok",
        }), 200

    proto_header = _negotiate_protocol_version(request.headers.get("MCP-Protocol-Version"))

    def _with_proto(resp_obj, status_code: int = 200):
        response = jsonify(resp_obj) if not isinstance(resp_obj, Response) else resp_obj
        response.status_code = status_code
        response.headers["MCP-Protocol-Version"] = proto_header
        return response

    user = _extract_api_user()
    if user is None and getattr(current_user, "is_authenticated", False):
        if not getattr(current_user, "is_guest", False) and (getattr(current_user, "username", "") or "").lower() != "guest":
            user = current_user
    if user is None:
        return _with_proto(_jsonrpc_error(None, -32001, "Unauthorized: valid API key or active login session required."), 401)
    if not is_allowed(user, "labelchat"):
        return _with_proto(_jsonrpc_error(None, -32003, "Forbidden: labelchat access is required."), 403)

    payload = request.get_json(silent=True)
    if payload is None:
        return _with_proto(_jsonrpc_error(None, -32700, "Parse error: expected JSON body."), 400)

    if isinstance(payload, list):
        if not payload:
            return _with_proto(_jsonrpc_error(None, -32600, "Invalid empty batch request."), 400)
        responses: List[Dict[str, Any]] = []
        for item in payload:
            resp, _ = _handle_single_message(item, user)
            if resp is not None:
                responses.append(resp)
        if not responses:
            return _with_proto(Response(status=202), 202)
        return _with_proto(responses, 200)

    resp, status = _handle_single_message(payload, user)
    if resp is None:
        return _with_proto(Response(status=status), status)
    return _with_proto(resp, status)
