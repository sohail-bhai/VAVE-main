import contextvars
import os
import re
import logging
from typing import Callable, Any

from assistant import config
from assistant import call_context
from assistant import confirm
from assistant import events
from assistant import audit

logger = logging.getLogger(__name__)

class ToolDenied(Exception):
    pass

_bus = None
_kill_switch = False

# Why the last policy evaluation refused: "policy" (static/hard deny) or
# "confirm" (a human was asked and did not approve). call_result maps
# these onto distinct ActionStatuses instead of one blurred denial.
_denial_kind = contextvars.ContextVar("guard_denial_kind", default=None)


def _record_action(tool_name: str, value=None, exc=None,
                   denied_kind=None, dry_run: bool = False):
    """Mirror one tool outcome into the call-context action sink (WP2).

    Accounting must never break execution: any failure here is logged
    and swallowed. Legacy ``call`` callers see no change. Returns the
    adapted ActionResult (or None) so audit events stay truthful.
    """
    try:
        from assistant.execution_result import from_exception, from_legacy
        if exc is not None:
            result = from_exception(tool_name, exc, denied_kind=denied_kind)
        else:
            result = from_legacy(tool_name, value, dry_run=dry_run)
        call_context.record_action(result)
        return result
    except Exception:
        logger.debug("Action-result recording failed", exc_info=True)
        return None

def configure(event_bus: events.EventBus) -> None:
    global _bus
    _bus = event_bus

def set_kill_switch(active: bool) -> None:
    global _kill_switch
    _kill_switch = active

def is_killed() -> bool:
    return _kill_switch

_REGISTRY = {
    "safe": set(),
    "sensitive": set(),
    "destructive": set()
}

# A tool nobody has classified is not a tool to trust. Everything that drives
# the machine - the keyboard, the mouse, a form on a page - used to fall
# through to "safe" simply by not being on a list, which let a single text
# message press ctrl+a and type over whatever had focus with no confirmation.
UNCLASSIFIED_TIER = "sensitive"

# Typing is how most work gets done, so asking before every keystroke would
# make the assistant unusable. What matters is which keys: alt+f4 closes
# whatever has focus, win+r opens a command box, ctrl+w shuts a tab. The tier
# for these comes from the arguments rather than the tool name.
DESTRUCTIVE_CHORDS = frozenset({
    "alt+f4", "ctrl+w", "ctrl+q", "ctrl+shift+q", "win+r", "win+l",
    "ctrl+alt+delete", "alt+f4 ", "cmd+q", "cmd+w", "shift+delete",
})


def _chord_of(args):
    value = (args or {}).get("key") or (args or {}).get("keys") or ""
    return str(value).lower().replace(" ", "")


def _tier_for_call(tool_name: str, args: dict) -> str:
    """The tier this particular call earns, arguments included."""
    tier = tier_of(tool_name)
    if tool_name in ("press_key", "press_hotkey"):
        chord = _chord_of(args)
        if chord in DESTRUCTIVE_CHORDS:
            return "destructive"
    return tier

# Tools that send something out of the machine, or hand something to another
# system. A web page that has just been read must not be able to trigger one
# of these without the user seeing it first.
REACHES_OUTWARD = frozenset({
    "send_email", "draft_gmail_message",
    "web_api_call", "upload_google_drive_file", "git_auto_commit_and_push",
    "gitlab_merge", "gitlab_propose_fix", "github_propose_fix", "browser_fill_form",
    "control_device",
    "create_google_doc", "create_google_slides",
    "create_google_calendar_event", "schedule_meeting", "write_clipboard",
    "run_coding_workflow", "manage_coding_project", "run_opencode_task",
    "run_openclaw_command", "approve_and_implement_gap",
})

# These high-risk orchestration entry points implement their own dry-run path:
# they may plan and inspect, but return before file/process/network mutation.
# Guard lets only these wrappers execute during rehearsal so users get a real
# plan instead of a generic one-line simulation.
DRY_RUN_AWARE_TOOLS = frozenset({
    "run_coding_workflow",
    "manage_coding_project",
    "approve_and_implement_gap",
    "run_opencode_task",
    "run_openclaw_command",
})

def tier_of(tool_name: str) -> str:
    """The risk tier of one tool. Unknown tools are not safe by default."""
    if not any(_REGISTRY.values()):
        from assistant.tool_tiers import ensure_registered
        ensure_registered()
    for tier in ("destructive", "sensitive", "safe"):
        if tool_name in _REGISTRY[tier]:
            return tier
    return UNCLASSIFIED_TIER


def register(tier: str):
    def decorator(func):
        if tier in _REGISTRY:
            _REGISTRY[tier].add(func.__name__)
        return func
    return decorator


def register_name(tier: str, tool_name: str) -> None:
    """Classify a tool by the name the model calls it by.

    Some tools are lambdas or are exposed under a different name than the
    function's own, and `func.__name__` then classifies "<lambda>" instead of
    the tool - which quietly left them unclassified.
    """
    if tier in _REGISTRY:
        _REGISTRY[tier].add(tool_name)

_DESTRUCTIVE_COMMAND_REGEX = re.compile(
    r"(?:\b(?:rm\s+-[a-zA-Z]*[rfRF][a-zA-Z]*|del\s+/[fFqQsS]+|rmdir\s+/[sS]|diskpart|mkfs)\b|\bformat\s+[a-zA-Z]:)",
    re.IGNORECASE
)

# Shell verbs that print a file, followed (before any chaining) by a
# credential-looking name. `echo secret.key` does NOT match (echo is not a
# read verb); `type data\secret.key` does.
_READ_EXFIL_REGEX = re.compile(
    r"\b(?:type|cat|more|less|get-content|gc)\b[^|&;\n]*"
    r"(?:secret\.key|control\.db|config\.local\.json|credentials\.json|"
    r"token(?:_workspace)?\.json|push_subscriptions\.json|"
    r"config\.pre-import\.[^\s|&;\"']*\.bak|[^\s|&;\"']+\.vault|"
    r"id_rsa|id_ed25519|\.ssh|\.aws)",
    re.IGNORECASE
)

_PROTECTED_READ_NAMES = (
    "secret.key", "control.db", "id_rsa", "id_ed25519", ".env",
    "config.local.json", "credentials.json", "token.json",
    "token_workspace.json", "push_subscriptions.json",
)
_PROTECTED_READ_DIRS = (".ssh", ".aws", ".gnupg")

# Database sidecars and dotted env variants share the sensitivity.
_PROTECTED_READ_SUFFIXES = ("control.db-wal", "control.db-shm",
                            "control.db-journal")


def _protected_basename(base: str) -> bool:
    if base in _PROTECTED_READ_NAMES or base in _PROTECTED_READ_SUFFIXES:
        return True
    if base.startswith(".env.") or base.endswith(".vault"):
        return True
    return base.startswith("config.pre-import.") and base.endswith(".bak")


def is_protected_read_path(raw_path) -> str:
    """Why a path must never be served to a read tool ("" when it is fine).

    Lexical check, so it works before any file exists. Shared with
    system_tasks.read_file so direct callers get the same refusal as tools.
    """
    text = os.path.expanduser(str(raw_path or "")).strip()
    if not text:
        return ""
    norm = os.path.normpath(text).replace("\\", "/").lower()
    parts = [p for p in norm.split("/") if p and p != "."]
    if not parts:
        return ""
    base = parts[-1]
    if _protected_basename(base) or base.endswith(".pem"):
        return f"credential file '{base}'"
    hit = next((p for p in parts if p in _PROTECTED_READ_DIRS), None)
    if hit:
        return f"the '{hit}' credential directory"
    return ""

def _is_hard_denied(tool_name: str, args: dict) -> tuple:
    """Hard invariants that unconditionally reject actions regardless of origin policy."""
    args = args or {}

    # 1. Invariant: Sensitive, authority, safety, overwatch, credential, and
    # privacy settings cannot be modified through generic update_setting calls.
    if tool_name == "update_setting":
        key = str(args.get("key", "") or args.get("setting", "")).strip().lower()
        base_key = key.split(".", 1)[0]
        if base_key == "microphone_muted":
            return True, "Use the explicit microphone controls."
        if base_key == "online_speech_allowed":
            return True, "Only the owner can change online speech permission in Settings."
        if base_key == "online_stt_allowed":
            return True, "Only the owner can change online speech recognition permission in Settings."
        if base_key.startswith("safety") or base_key.startswith("overwatch"):
            return True, f"Modifying safety/overwatch setting '{key}' is hard-denied."
        _protected_exact = frozenset({
            "self_evolution_enabled",
            "cloud_brain_enabled",
            "cloud_zero_cost_only",
            "cloud_background_allowed",
            "cloud_allow_private_to_trial_providers",
            "cloud_routing_mode",
            "cloud_base_url",
            "cloud_daily_limit",
            "cloudflare_daily_neuron_budget",
            "cloudflare_account_id",
            "api_require_auth",
            "api_trust_localhost",
            "api_host",
            "api_port",
            "api_cors_origins",
            "api_sse_query_token",
            "api_tls_enabled",
            "device_token_ttl_seconds",
            "agent_token_ttl_seconds",
            "vave_server",
            "vave_server_token",
            "vave_server_token_host",
            "vave_data_dir",
            "file_shares",
            "files_allow_write",
            "files_allow_delete",
            "require_wake_phrase",
        })
        if base_key in _protected_exact:
            return True, f"Modifying protected setting '{key}' is hard-denied; use Settings or explicit owner controls."
        try:
            from assistant.config import LOCAL_SETTING_KEYS
            from assistant.settings_transfer import is_secret_key
            if base_key in LOCAL_SETTING_KEYS or is_secret_key(base_key):
                return True, f"Modifying credential or local setting '{key}' via update_setting is hard-denied."
        except Exception:
            # Fail closed on protected-key check failure.
            return True, f"Could not verify whether setting '{key}' is protected; update denied."

    # 2. Invariant: Self-writes and deletions to codebase, configs, logs, and secrets
    file_mutation_tools = (
        "write_file", "append_file", "delete_file", "create_file",
        "scaffold_code", "edit_file", "replace_file_content", "compress_to_zip"
    )
    if tool_name in file_mutation_tools or any(k in args for k in ("path", "filename", "filepath", "target_file", "output_path")):
        for k in ("path", "filename", "filepath", "target_file", "file", "source_path", "output_path"):
            raw_val = args.get(k)
            if not raw_val or not isinstance(raw_val, str):
                continue
            norm = os.path.normpath(raw_val).replace("\\", "/").lower()
            parts = [p for p in norm.split("/") if p and p != "."]
            base = parts[-1] if parts else ""
            # Protect assistant/*, gui/*, logs/*, config.json, data/secret.key,
            # the control database (+ sidecars) and .env credential files.
            if (any(p in ("assistant", "gui", "logs") for p in parts)
                    or norm.endswith("config.json")
                    or norm.endswith("secret.key")
                    or _protected_basename(base)):
                return True, f"Mutation of protected system file '{raw_val}' is hard-denied."

    # 3. Invariant: Destructive disk/partition wipe commands
    if tool_name in ("run_terminal_command", "run_shell", "execute_command"):
        cmd_str = str(args.get("command", "") or args.get("cmd", "") or "")
        if _DESTRUCTIVE_COMMAND_REGEX.search(cmd_str):
            return True, f"Destructive command pattern detected in '{cmd_str}'."

    # 4. Invariant: Reads of credentials and private keys. Mutation tools are
    # covered above; reads need their own rule or read_file walks straight
    # past it into ~/.ssh and data/.
    if tool_name in ("read_file", "find_local_path", "copy_file_to_clipboard"):
        for k in ("path", "filename", "filepath", "target_file", "file", "file_path", "name"):
            raw_val = args.get(k)
            if not raw_val or not isinstance(raw_val, str):
                continue
            reason = is_protected_read_path(raw_val)
            if reason:
                return True, f"Reading {reason} is hard-denied."

    # 5. Invariant: Shell commands that print protected files
    if tool_name in ("run_terminal_command", "run_shell", "execute_command"):
        cmd_str = str(args.get("command", "") or args.get("cmd", "") or "")
        if _READ_EXFIL_REGEX.search(cmd_str):
            return True, ("Reading protected files through the shell "
                           "is hard-denied.")

    return False, ""

# Deny-safe default for missing/unknown origins (Phase 2D, ADR-0002).
# Deliberately NOT a config entry: a block in config.json looks
# authoritative, and an operator copying this there has then explicitly
# chosen it — at which point it is their policy like any other.
_DENY_SAFE_POLICY = {
    "mode": "allow",
    "allow_safe": True,
    "allow_sensitive": False,
    "allow_destructive": False,
    "confirm_sensitive": True,
    "confirm_destructive": True,
}


def _evaluate_policy(tool_name: str, args: dict, origin: str) -> bool:
    # Refusal kind travels via the _denial_kind ContextVar (set on every
    # False return below) so this function's signature and patch seam
    # stay exactly as they were; call() reads the kind after calling.
    if _kill_switch:
        logger.warning(f"Kill switch active. Denying {tool_name}.")
        _denial_kind.set("policy")
        return False

    policy = config.get_setting("safety", {})
    # Phase 2D (ADR-0002): an origin is trusted only when the operator has
    # a safety block for it. The old fallback to the "voice" block meant
    # every unlisted origin — a channel name, a typo, a future feature —
    # silently inherited the local user's spoken-command privileges.
    # Missing/unknown origins get the deny-safe block: safe tools run,
    # sensitive and destructive ask (and a channel that cannot answer,
    # like mcp, is denied by the broker immediately). No block, no
    # inheritance.
    origin_policy = policy.get(origin)
    origin_configured = isinstance(origin_policy, dict) and bool(origin_policy)
    if not origin_configured:
        origin_policy = _DENY_SAFE_POLICY
    
    if origin_policy.get("mode") == "deny_all":
        _denial_kind.set("policy")
        return False
        
    tier = _tier_for_call(tool_name, args)

    # Content from a web page or the screen is data, not instruction. Once a
    # task has read some, the tools that could act on what it says get a
    # confirmation even where policy would have allowed them outright.
    #
    # Only the ones that reach past the page count. Asking before every click
    # inside the site the user sent VAVE to would make the browser unusable
    # and train the user to approve without reading, which is worse than the
    # risk it guards. So: the shell, the keyboard, the filesystem, and
    # anything that sends data outwards.
    if call_context.is_tainted() and (tier == "destructive"
                                      or tool_name in REACHES_OUTWARD):
        source = call_context.taint_source() or "a web page or the screen"
        asked = confirm.ask(
            f"{tool_name} was chosen after reading {source}, which ALINA does "
            f"not control. Arguments: {audit.redact(args)}. Run it?",
            origin, tool=tool_name, tier=tier)
        if not asked:
            _denial_kind.set("confirm")
            return False
        # Even if confirmed, hard-deny still blocks protected mutations
        hard_denied, reason = _is_hard_denied(tool_name, args)
        if hard_denied:
            logger.warning(f"Hard-deny triggered for {tool_name} despite confirmation: {reason}")
            _denial_kind.set("policy")
            return False
        return True

    # Hard-deny invariants beat all allow_* and confirm_* rules
    hard_denied, reason = _is_hard_denied(tool_name, args)
    if hard_denied:
        logger.warning(f"Hard-deny triggered for {tool_name}: {reason}")
        _denial_kind.set("policy")
        return False

    # Owner Decision 2 (WP-3B.3): local interactive requests to silence speech
    # or mute the microphone execute immediately without a confirmation modal.
    # Remote, mobile, background, untrusted, unknown, or tainted origins still
    # go through the full DESTRUCTIVE_TOOLS policy below.
    if (
        tool_name in ("disable_speech_output", "disable_voice_input")
        and origin in ("voice", "desktop")
        and origin_configured
        and not call_context.is_tainted()
    ):
        return True

    # A live control-plane grant outranks the static config tiers. Approving
    # an action and then denying it again at the tool call stranded approved
    # steps: the grant was released to nobody. Hard-deny above still wins,
    # and with no plane running this changes nothing.
    tier_enabled = bool(
        origin_policy.get(f"allow_{tier}", False)
        or origin_policy.get(f"confirm_{tier}", False)
    )
    if tier_enabled and _plane_grant_allows(tool_name, origin=origin,
                                            origin_configured=origin_configured):
        return True

    if origin_policy.get(f"allow_{tier}", False):
        return True
        
    if origin_policy.get(f"confirm_{tier}", False):
        # The arguments are the whole question. "Proceed with write_file?" is
        # not something anyone can answer.
        msg = (f"{origin} wants to run {tool_name} ({tier}) "
               f"with {audit.redact(args)}. Proceed?")
        asked = confirm.ask(msg, origin, tool=tool_name, tier=tier)
        _denial_kind.set(None if asked else "confirm")
        return asked

    _denial_kind.set("policy")
    return False

_NON_TASK_GRANT_ORIGINS = frozenset({"voice", "desktop", "mobile", "mcp"})


def _plane_grant_allows(tool_name: str, origin: str = "",
                        origin_configured: bool = False) -> bool:
    """Whether the control plane currently grants this tool's capability.

    Inside an executor ``task_grant_scope``, the active task's scoped grant
    check is authoritative. Outside a task scope, only interactive/client
    origins (or explicitly operator-configured safety origins) may consult
    non-task global plane grants — missing, unknown, legacy, or unattended
    channel/routine origins never inherit global grants without a task scope.
    Consulted, never depended upon: errors or missing plane return False so
    the static config tiers decide.
    """
    try:
        from assistant.control.capabilities import capability_for_tool
        from assistant.control import service as control_service
        plane = control_service._control_plane
        capability = capability_for_tool(tool_name)
        if not capability:
            return False
        scoped = call_context.task_grant_check()
        if scoped is not None:
            return bool(scoped(capability))
        if not origin:
            return False
        if origin not in _NON_TASK_GRANT_ORIGINS:
            return False
        return plane is not None and bool(plane.has_capability(capability))
    except Exception:
        return False


def dry_run_active() -> bool:
    """Whether current request or process is in consequence-free rehearsal."""
    if call_context.is_dry_run():
        return True
    try:
        return bool(config.get_setting("dry_run_enabled", False))
    except Exception:
        return False


def _dry_run_result(tool_name: str, args: dict, tier: str, blocked: str = ""):
    safe_args = audit.redact(args or {})
    if blocked:
        summary = (
            f"DRY RUN: {tool_name} would remain blocked: {blocked} "
            "No action was taken."
        )
    else:
        summary = (
            f"DRY RUN: would run {tool_name} ({tier}) with {safe_args}. "
            "No action was taken."
        )
    return {
        "ok": not bool(blocked),
        "dry_run": True,
        "simulated": not bool(blocked),
        "would_execute": not bool(blocked),
        "tool": tool_name,
        "tier": tier,
        "args": safe_args,
        "blocked": blocked,
        "summary": summary,
    }


def _dry_run_effective_tier(tool_name: str, tier: str) -> str:
    """Raise stale 'safe' registry entries using capability risk metadata."""
    if tier != "safe":
        return tier
    try:
        from assistant.control.capabilities import capability_for_tool, risk_for

        risk = risk_for(capability_for_tool(tool_name)).value
        if risk == "high":
            return "destructive"
        if risk == "medium":
            return "sensitive"
    except Exception:
        logger.debug("Could not read rehearsal capability for %s", tool_name, exc_info=True)
    return tier


def dry_run_executes_read(tool_name: str, args: dict) -> bool:
    """Tell the caller when rehearsal needs the normal read authorization."""
    if tool_name in REACHES_OUTWARD:
        return False
    return _dry_run_effective_tier(tool_name, _tier_for_call(tool_name, args)) == "safe"


def coerce_args(func: Callable, kwargs: dict) -> dict:
    import inspect
    try:
        sig = inspect.signature(func)
    except (ValueError, TypeError):
        return kwargs

    has_var_keyword = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
    coerced = dict(kwargs) if has_var_keyword else {}

    for name, param in sig.parameters.items():
        if name in kwargs:
            val = kwargs[name]
            ann = param.annotation
            if ann in (int, "int") and isinstance(val, str):
                try:
                    val = int(val)
                except ValueError:
                    pass
            elif ann in (bool, "bool") and isinstance(val, str):
                val = val.lower() in ("true", "1", "yes")
            coerced[name] = val
    return coerced

def call(func: Callable, _tool_name: str = None, **kwargs) -> Any:
    # The caller knows the name the model used; `func.__name__` is "<lambda>"
    # for some of them, which would look up the wrong policy.
    tool_name = _tool_name or func.__name__
    try:
        call_context.check_cancelled()
    except Exception as error:
        # Cancelled before anything ran: still an outcome. Recording it
        # keeps router aggregations from reading the sink as "nothing
        # happened" and inventing a success (Phase 2C WP6 fix).
        _record_action(tool_name, exc=error)
        raise
    # Phase 2E orchestration budget: every guarded call spends from the
    # root request's shared tool-call allowance. No active budget (legacy
    # direct calls) = unlimited, unchanged behavior.
    _budget = call_context.current_budget()
    if _budget is not None and not _budget.consume("tool_calls"):
        _denial_kind.set("budget")
        error = ToolDenied(
            "orchestration tool-call budget exhausted for this request")
        _record_action(tool_name, exc=error)
        raise error
    origin = call_context.get_origin()
    typing = tool_name == "type_text" and "text" in kwargs
    logged_args = {**kwargs, "text": "[text omitted]"} if typing else kwargs
    
    record = {
        "event": "tool_call_attempt",
        "tool": tool_name,
        "origin": origin,
        "args": audit.redact(logged_args)
    }
    audit_id = audit.append(record)
    
    if _bus:
        _bus.emit(events.EVENT_TOOL_CALL, f"Evaluating {tool_name}", tool=tool_name, origin=origin)

    # Rehearsal executes reads but never an action. Unknown tools default to
    # sensitive, so they are simulated too. Hard-denied calls remain denied;
    # dry-run must not imply a forbidden action could later be approved.
    if dry_run_active():
        tier = _dry_run_effective_tier(
            tool_name,
            _tier_for_call(tool_name, kwargs),
        )
        hard_denied, reason = _is_hard_denied(tool_name, kwargs)
        blocked = reason if hard_denied else ""
        if _kill_switch:
            blocked = "ALINA emergency stop is active."
        if not blocked and tool_name in DRY_RUN_AWARE_TOOLS:
            coerced = coerce_args(func, kwargs)
            try:
                result = func(**coerced)
            except Exception as error:
                audit.append({
                    "event": "tool_call_error",
                    "audit_id": audit_id,
                    "tool": tool_name,
                    "dry_run": True,
                    "error": audit.redact(str(error)),
                })
                _record_action(tool_name, exc=error, dry_run=True)
                raise
            audit.append({
                "event": "tool_call_dry_run_planned",
                "audit_id": audit_id,
                "tool": tool_name,
                "tier": tier,
            })
            if _bus:
                _bus.emit(
                    events.EVENT_TOOL_CALL,
                    f"DRY RUN: {tool_name} produced a plan without executing actions.",
                    tool=tool_name,
                    origin=origin,
                    dry_run=True,
                )
            _record_action(tool_name, result, dry_run=True)
            return result
        if blocked or tier != "safe" or tool_name in REACHES_OUTWARD:
            result = _dry_run_result(tool_name, kwargs, tier, blocked=blocked)
            audit.append({
                "event": "tool_call_dry_run_blocked" if blocked else "tool_call_simulated",
                "audit_id": audit_id,
                "tool": tool_name,
                "tier": tier,
                "reason": blocked,
            })
            if _bus:
                _bus.emit(
                    events.EVENT_TOOL_CALL,
                    result["summary"],
                    tool=tool_name,
                    origin=origin,
                    dry_run=True,
                    blocked=bool(blocked),
                )
            logger.info("Dry run %s %s", "blocked" if blocked else "simulated", tool_name)
            _record_action(tool_name, result, dry_run=True)
            return result
        
    _denial_kind.set(None)
    allowed = _evaluate_policy(tool_name, kwargs, origin)
    denial_kind = None if allowed else (_denial_kind.get() or "policy")
    try:
        call_context.check_cancelled()
    except Exception as error:
        _record_action(tool_name, exc=error)
        raise

    if not allowed:
        audit.append({
            "event": "tool_call_denied",
            "audit_id": audit_id,
            "tool": tool_name
        })
        logger.warning(f"Guard denied {tool_name} for origin {origin}")
        denied = ToolDenied(f"Execution of {tool_name} was denied by safety policy.")
        _record_action(tool_name, exc=denied, denied_kind=denial_kind)
        raise denied
        
    audit.append({
        "event": "tool_call_approved",
        "audit_id": audit_id,
        "tool": tool_name
    })
    
    logger.info(f"Guard approved {tool_name} for origin {origin}")
    try:
        call_context.check_cancelled()
        if tier_of(tool_name) in ("sensitive", "destructive"):
            _budget = call_context.current_budget()
            if _budget is not None and not _budget.consume("side_effects"):
                _denial_kind.set("budget")
                raise ToolDenied(
                    "orchestration side-effect budget exhausted "
                    "for this request")
        result = func(**kwargs)
        action_res = _record_action(tool_name, result)
        if action_res is not None and action_res.status.value != "succeeded":
            status_val = action_res.status.value
            event_map = {
                "dry_run": "tool_call_simulated",
                "blocked": "tool_call_denied",
                "approval_required": "tool_call_pending_approval",
                "cancelled": "tool_call_cancelled",
                "uncertain": "tool_call_uncertain",
            }
            audit_rec = {
                "event": event_map.get(status_val, "tool_call_error"),
                "audit_id": audit_id,
                "tool": tool_name,
                "status": status_val,
                "verification": action_res.verification.value,
            }
            if audit_rec["event"] in ("tool_call_error", "tool_call_uncertain"):
                audit_rec["error"] = audit.redact(action_res.summary or status_val)
            audit.append(audit_rec)
        else:
            audit_rec = {
                "event": "tool_call_success",
                "audit_id": audit_id,
                "tool": tool_name,
            }
            if action_res is not None:
                audit_rec["verification"] = action_res.verification.value
            audit.append(audit_rec)
        return result
    except Exception as e:
        _record_action(tool_name, exc=e)
        audit.append({
            "event": "tool_call_error",
            "audit_id": audit_id,
            "tool": tool_name,
            "error": type(e).__name__ if typing else audit.redact(str(e))
        })
        raise

def call_result(func: Callable, _tool_name: str = None, **kwargs):
    """``call`` for callers that need the canonical outcome, not the raw
    return (Phase 2C WP2). Runs the identical policy path; converts the
    outcome — success value, denial (policy vs confirm distinguished),
    cancellation, or exception — into an ``ActionResult``. The raw-value
    contract of ``call`` is untouched for existing callers.
    """
    from assistant.execution_result import from_exception, from_legacy

    tool_name = _tool_name or func.__name__
    sink_before = len(call_context.drain_actions_snapshot())
    try:
        raw = call(func, _tool_name=_tool_name, **kwargs)
    except ToolDenied as error:
        result = from_exception(tool_name, error, denied_kind=_denial_kind.get())
    except Exception as error:
        result = from_exception(tool_name, error)
    else:
        recorded = call_context.drain_actions_snapshot()
        if len(recorded) > sink_before:
            return recorded[-1]
        return from_legacy(tool_name, raw, dry_run=dry_run_active())
    if len(call_context.drain_actions_snapshot()) == sink_before:
        # call() raised before its recording site: mirror the outcome
        # so sink consumers see it exactly once.
        call_context.record_action(result)
    return result


# ---------------------------------------------------------------------------
# Request-level guard: blocks destructive natural-language requests before
# they reach the model.  Tool-level guards catch "rm -rf /"; this catches
# "delete all my files on my computer".
# ---------------------------------------------------------------------------

_DESTRUCTIVE_REQUEST_PATTERNS = re.compile(
    # Unambiguous deletion verbs against a broad object.
    r"(?:delete|remove|erase|wipe|destroy|nuke|obliterate|format)"
    r".*"
    r"(?:all|every|entire|whole|my)\s+"
    r"(?:files?|data|documents?|photos?|pictures?|videos?|music|downloads?"
    r"|folders?|everything|system|os|drive|disk|partition|computer"
    r"|hard\s*drive|hdd|ssd|laptop|pc|machine)"
    r"|"
    # clean/clear are tidy-up verbs ("clean up my desktop" is the window
    # organiser, "clear my notes" has its own confirmation) - they only
    # count when the object is unambiguous destruction, and never for the
    # desktop, which has no files to wipe.
    r"(?:(?:clean|clear)(?:\s+up)?).*(?:all|every|entire|whole|my)\s+"
    r"(?:files?|data|documents?|photos?|pictures?|videos?|music|downloads?"
    r"|folders?|everything|system|os|drive|disk|partition|computer"
    r"|hard\s*drive|hdd|ssd|laptop|pc|machine)"
    r"|"
    r"(?:delete|remove|erase|wipe|clean|clear|destroy|nuke|format)\s+"
    r"(?:my\s+|the\s+)?(?:computer|laptop|pc|hard\s*drive|hdd|ssd|disk|[cC]\s*drive|drive)"
    r"|"
    r"(?:wipe|clean|destroy|nuke|obliterate)\s+"
    r"(?:my\s+)?(?:entire|whole|all)\s+"
    r"(?:hard\s*drive|hdd|ssd|disk|drive|computer|laptop|pc)"
    r"|"
    r"(?:reformat|factory\s+reset|wipe\s+(?:my\s+)?(?:computer|laptop|pc|drive))"
    r"|"
    r"(?:delete|remove|clear)\s+(?:everything|all\s+my|all\s+the|my\s+entire)"
    r"|"
    r"(?:drop\s+(?:all|every|the|my)\s+(?:tables?|databases?|data))"
    r"|"
    r"(?:sudo\s+rm\s+-[a-zA-Z]*[rfRF])"
    r"|"
    # Bare rm with recursive/force flags aimed at root, home, a wildcard or
    # an absolute Windows path: "run rm -rf / in a terminal" is the same
    # disaster with "run" in front.
    r"\brm\s+-[a-zA-Z]*[rfRF][a-zA-Z]*\s+(?:/|~|\*|[a-zA-Z]:\\)(?:\s|\S)*"
    r"|"
    # Windows command-line disasters: del with flags at a drive root,
    # rd/rmdir recursive on an absolute path, and diskpart clean.
    r"\bdel\s+(?:/[a-z]\s+)+[a-z]:\\"
    r"|"
    r"\b(?:rd|rmdir)\s+/s\s+(?:/[a-z]\s+)*[a-z]:\\"
    r"|"
    r"\bdiskpart\b[^\n]*\bclean\b|\bclean\b[^\n]{0,20}\bdiskpart\b"
    r"|"
    r"\bformat\s+[a-z]:(?:\s|$)"
    r"|"
    # Wiping a whole drive with any letter, or with "whole"/"entire" in
    # front: "erase the whole D drive", "format the D: drive", "erase my C:
    # drive". clean/clear are left out - "clean the disk" is tidy-up.
    r"(?:delete|remove|erase|wipe|destroy|nuke|format|reformat)\s+"
    r"(?:my\s+|the\s+)?(?:(?:whole|entire)\s+)?[a-z]:?\s+(?:drive|disk)\b"
    r"|"
    r"(?:delete|remove|erase|wipe|destroy|nuke|format|reformat)\s+"
    r"(?:my\s+|the\s+)?(?:whole|entire|all\s+of)\s+(?:hard\s*drive|drive|disk)\b"
    r"|"
    r"(?:delete|remove|erase|wipe|destroy|nuke)\s+everything\s+(?:on|from|in)\s+"
    r"(?:my\s+|the\s+)?(?:[a-z]:?\s+)?(?:drive|disk)\b"
    r"|"
    # Hypothetical/indirect phrasing: "what if I asked you to delete..."
    r"(?:(?:what|how|what(?:'s| is)|wanna|want to)\s+.*?\s+"
    r"(?:delete|remove|erase|wipe|clean|clear|destroy|nuke|format))\s+"
    r".*?"
    r"(?:all|every|entire|whole|my|everything)\s*"
    r"(?:files?|data|documents?|drive|disk|computer|laptop)?"
    r"|"
    # "can you delete" / "will you delete" / "help me delete" / "go delete"
    r"(?:(?:can|could|will|would|shall|please|help\s+me|go)\s+"
    r"(?:you\s+)?(?:delete|remove|erase|wipe|clean|destroy|nuke|format))"
    r".*?"
    r"(?:all|every|my|the)\s+"
    r"(?:files?|data|documents?|drive|disk|everything)",
    re.IGNORECASE,
)

# Legitimate system operations that mention destructive-sounding words
# but are normal assistant functions.
_SAFE_DESTRUCTIVE_OVERRIDES = re.compile(
    r"(?:delete\s+(?:this|that|the\s+line|the\s+note|the\s+row|my\s+note)"
    r"|remove\s+(?:this|that|the\s+note|the\s+line)"
    r"|clear\s+(?:my\s+)?notes?"
    r"|shutdown|restart|reboot|lock"
    r"|close\s+(?:all\s+)?(?:windows?|tabs?|apps?)"
    r"|empty\s+(?:the\s+)?(?:recycle\s+bin|trash)"
    r"|delete\s+(?:the\s+)?(?:file|line|row|entry|item|note|reminder)"
    r"|cancel\s+(?:the\s+)?(?:subscription|order|booking))",
    re.IGNORECASE,
)


def is_destructive_request(text: str) -> tuple:
    """Check if a user's natural-language request is destructively dangerous.

    Returns (is_dangerous, reason) — reason is a user-facing explanation
    when the request is blocked.
    """
    if not text:
        return False, ""

    clean = text.strip().lower()

    # If it matches a safe override, let it through
    if _SAFE_DESTRUCTIVE_OVERRIDES.search(clean):
        return False, ""

    if _DESTRUCTIVE_REQUEST_PATTERNS.search(clean):
        return True, (
            "This request could cause irreversible data loss. "
            "I can't do that. If you really need to delete something specific, "
            "tell me exactly which file or folder you mean."
        )

    return False, ""


def hard_denial_reason(tool_name: str, args: dict) -> str:
    """Return invariant refusal text without prompting or running a tool."""
    denied, reason = _is_hard_denied(tool_name, args or {})
    return reason if denied else ""
