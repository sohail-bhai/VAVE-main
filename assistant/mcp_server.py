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

Phase 2D (ADR-0002, F-02): requests run under origin `mcp` with its own
safety block (mobile mirror). Safe tools run; sensitive and destructive
tiers need a control-plane grant (or a stored approval) — the confirm
broker denies immediately for `mcp` instead of stalling the host for a
minute, and seeing a tool in `tools/list` grants nothing by itself:
permission is decided per call, at the guard.
"""

from __future__ import annotations

import fnmatch
import json
import sys
from typing import Dict

from assistant.tool_tiers import ensure_registered

ensure_registered()

PROTOCOL_VERSION = "2024-11-05"
RISKY = {"high", "critical"}

# A served session may make this many tool calls before it has to be restarted.
# An external model in a loop is not a failure mode anyone watches: it is an
# unattended process spending real time on a real machine. 0 disables the cap.
DEFAULT_MAX_CALLS = 100


class SessionLimits:
    """What one MCP session is allowed: which tools, and how many calls.

    `--allow-risky` already answers "how dangerous". This answers "how much and
    which", which is the other half of handing a client the tool surface: a
    research client has no business calling `write_file`, and no session should
    be able to call anything ten thousand times.
    """

    def __init__(self, allow_tools=None, max_calls=DEFAULT_MAX_CALLS):
        self.allow_tools = [str(pattern).strip()
                            for pattern in (allow_tools or [])
                            if str(pattern).strip()]
        try:
            self.max_calls = int(max_calls or 0)
        except (TypeError, ValueError):
            self.max_calls = DEFAULT_MAX_CALLS
        self.calls = 0

    def permits(self, name):
        if not self.allow_tools:
            return True
        return any(fnmatch.fnmatchcase(name, pattern)
                   for pattern in self.allow_tools)

    def take(self, name):
        """Count one call. Returns a refusal message, or '' when allowed."""
        if not self.permits(name):
            return (f"Refused: {name} is not on this server's tool allowlist "
                    f"({', '.join(self.allow_tools)}).")
        if self.max_calls and self.calls >= self.max_calls:
            return (f"Refused: this session's budget of {self.max_calls} tool "
                    "call(s) is spent. Restart the server for a new one.")
        self.calls += 1
        return ""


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


def call_tool(name: str, arguments=None, allow_risky: bool = False,
              limits: "SessionLimits | None" = None) -> dict:
    """Run one VAVE tool and answer in MCP's content shape."""
    from assistant import call_context, guard
    from assistant.control import capabilities
    from assistant.tool_registry import AVAILABLE_FUNCTIONS
    from assistant.tool_tiers import ensure_registered

    ensure_registered()
    arguments = arguments if isinstance(arguments, dict) else {}
    if name not in _tool_functions():
        return _error(f"Unknown tool: {name}")
    # The allowlist and the budget are checked before anything runs, so a
    # refused call costs no work and is not counted against the budget.
    if limits is not None:
        refusal = limits.take(name)
        if refusal:
            return _error(refusal)

    capability = capabilities.capability_for_tool(name)
    if not allow_risky and (
        not capability
        or not capabilities.is_known(capability)
        or capabilities.risk_for(capability).value in RISKY
    ):
        note = _capability_note(name) or f"{name} has no mapped capability."
        return _error(
            f"Refused: {note} An external client cannot reach unmapped or "
            "high-risk tools; start the server with --allow-risky if that "
            "is really what you want.")

    function = AVAILABLE_FUNCTIONS.get(name)
    if function is None:
        return _error(f"Tool {name} is described but not implemented.")

    # Isolate MCP requests from voice origin (which would block stdio waiting
    # on a spoken confirmation) and prevent taint from leaking across calls.
    call_context.clear_taint()
    origin_token = call_context.set_origin("mcp")
    try:
        coerced = guard.coerce_args(function, arguments)
        # Keep unexpected keys so Python raises TypeError -> Bad arguments.
        call_kwargs = {**arguments, **coerced}
        # The same door every other caller uses: policy, confirmation and the
        # audit ledger apply to an MCP client exactly as they do to the brain.
        result = guard.call(function, _tool_name=name, **call_kwargs)
    except TypeError as error:
        return _error(f"Bad arguments for {name}: {error}")
    except (guard.ToolDenied, PermissionError) as error:
        return _error(f"Refused: {error}")
    except Exception as error:  # a tool raising must not kill the server
        return _error(f"{name} failed: {error}")
    finally:
        call_context.clear_taint()
        call_context.reset_origin(origin_token)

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


def handle(request, allow_risky: bool = False, limits=None):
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
            allow_risky=allow_risky, limits=limits))
    if request_id is None:
        return None  # a notification such as notifications/initialized
    return _failure(request_id, -32601, f"Method not found: {method}")


def _success(request_id, result):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _failure(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id,
            "error": {"code": code, "message": message}}


def serve(stdin=None, stdout=None, allow_risky: bool = False, limits=None) -> int:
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
                answers = [handle(item, allow_risky, limits) for item in request]
                response = [answer for answer in answers if answer is not None]
            else:
                response = handle(request, allow_risky, limits)
        if response is None or response == []:
            continue
        stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        stdout.flush()
    return 0


def _option(arguments, flag, default=None):
    """The value after `flag`, for the small hand-rolled CLI here."""
    if flag not in arguments:
        return default
    index = arguments.index(flag)
    if index + 1 >= len(arguments):
        return default
    return arguments[index + 1]


def limits_from_arguments(arguments):
    """`--allow-tools a,b` and `--max-calls N`, in one place for tests."""
    allow = _option(arguments, "--allow-tools", "") or ""
    patterns = [part.strip() for part in str(allow).split(",") if part.strip()]
    max_calls = _option(arguments, "--max-calls", DEFAULT_MAX_CALLS)
    return SessionLimits(allow_tools=patterns, max_calls=max_calls)


def main(argv=None) -> int:
    arguments = sys.argv[1:] if argv is None else list(argv)
    if "--list" in arguments:
        print(json.dumps({"tools": tool_list()}, indent=2, ensure_ascii=False))
        return 0
    limits = limits_from_arguments(arguments)
    return serve(allow_risky="--allow-risky" in arguments, limits=limits)


if __name__ == "__main__":
    raise SystemExit(main())
