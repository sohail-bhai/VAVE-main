"""VAVE's tools over MCP, so another agent can drive this machine.

The Model Context Protocol is how Claude Desktop, Cursor and Codex call tools
that live outside them. VAVE already has the hard part: ~60 registered tools,
a guard that decides policy, confirmation, an audit ledger and a capability
catalog with a risk tier per tool.

This is a stdio server (JSON-RPC 2.0), no SDK and no new dependency:

    python -m assistant.mcp_server                 # serve
    python -m assistant.mcp_server --list          # what a client would see

Safety is not bolted on afterwards: every call still goes through
`guard.call`, and a high or critical capability is refused unless the operator
started the server with `--allow-risky`. An external model asking to delete
files is exactly the case this server must not silently allow.
"""

from __future__ import annotations

import json
import sys
from typing import Dict

PROTOCOL_VERSION = "2024-11-05"
RISKY = {"high", "critical"}


def _tool_functions() -> Dict[str, dict]:
    """name -> the tool's MCP-facing definition, from the model's own schema."""
    from assistant.tool_schemas import LLM_TOOLS

    tools = {}
    for entry in LLM_TOOLS:
        function = entry.get("function") if isinstance(entry, dict) else None
        if isinstance(function, dict) and function.get("name"):
            tools[function["name"]] = function
    return tools


def tool_list() -> list:
    tools = []
    for name, function in sorted(_tool_functions().items()):
        tools.append({
            "name": name,
            "description": function.get("description", ""),
            "inputSchema": function.get("parameters") or {"type": "object",
                                                          "properties": {}},
        })
    return tools


def _capability_note(name: str) -> str:
    from assistant.control import capabilities

    capability = capabilities.capability_for_tool(name)
    if not capability:
        return ""
    return (f"{name} needs `{capability}` "
            f"({capabilities.risk_for(capability).value}): "
            f"{capabilities.describe(capability)}.")


def call_tool(name: str, arguments=None, allow_risky: bool = False) -> dict:
    """Run one VAVE tool and answer in MCP's content shape."""
    from assistant.control import capabilities

    arguments = arguments if isinstance(arguments, dict) else {}
    if name not in _tool_functions():
        return _error(f"Unknown tool: {name}")

    capability = capabilities.capability_for_tool(name)
    if (capability and not allow_risky
            and capabilities.risk_for(capability).value in RISKY):
        return _error(
            f"Refused: {_capability_note(name)} An external client cannot "
            "reach high-risk tools; start the server with --allow-risky if "
            "that is really what you want.")

    from assistant import guard
    from assistant.tool_registry import AVAILABLE_FUNCTIONS

    function = AVAILABLE_FUNCTIONS.get(name)
    if function is None:
        return _error(f"Tool {name} is described but not implemented.")

    try:
        # The same door every other caller uses: policy, confirmation and the
        # audit ledger apply to an MCP client exactly as they do to the brain.
        result = guard.call(function, _tool_name=name, **arguments)
    except TypeError as error:
        return _error(f"Bad arguments for {name}: {error}")
    except PermissionError as error:
        return _error(f"Refused: {error}")
    except Exception as error:  # a tool raising must not kill the server
        return _error(f"{name} failed: {error}")

    return {"content": [{"type": "text", "text": _as_text(result)}],
            "isError": False}


def _as_text(result) -> str:
    if isinstance(result, str):
        return result
    try:
        return json.dumps(result, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(result)


def _error(message: str) -> dict:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def handle(request, allow_risky: bool = False):
    """One JSON-RPC request in, one response out (None for notifications)."""
    if not isinstance(request, dict):
        return _failure(None, -32600, "Invalid Request")
    method = request.get("method")
    request_id = request.get("id")
    params = request.get("params") if isinstance(request.get("params"), dict) else {}

    if method == "initialize":
        from assistant.crash_report import app_version

        return _success(request_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "serverInfo": {"name": "vave", "version": app_version()},
            "capabilities": {"tools": {"listChanged": False}},
        })
    if method == "ping":
        return _success(request_id, {})
    if method == "tools/list":
        return _success(request_id, {"tools": tool_list()})
    if method == "tools/call":
        return _success(request_id, call_tool(
            str(params.get("name") or ""), params.get("arguments"),
            allow_risky=allow_risky))
    if request_id is None:
        return None  # a notification such as notifications/initialized
    return _failure(request_id, -32601, f"Method not found: {method}")


def _success(request_id, result):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _failure(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id,
            "error": {"code": code, "message": message}}


def serve(stdin=None, stdout=None, allow_risky: bool = False) -> int:
    """Read newline-delimited JSON-RPC until stdin closes."""
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for line in stdin:
        text = line.strip()
        if not text:
            continue
        try:
            request = json.loads(text)
        except ValueError:
            response = _failure(None, -32700, "Parse error")
        else:
            if isinstance(request, list):  # batch
                answers = [handle(item, allow_risky) for item in request]
                response = [answer for answer in answers if answer is not None]
            else:
                response = handle(request, allow_risky)
        if response is None or response == []:
            continue
        stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        stdout.flush()
    return 0


def main(argv=None) -> int:
    arguments = sys.argv[1:] if argv is None else list(argv)
    if "--list" in arguments:
        print(json.dumps({"tools": tool_list()}, indent=2, ensure_ascii=False))
        return 0
    return serve(allow_risky="--allow-risky" in arguments)


if __name__ == "__main__":
    raise SystemExit(main())
