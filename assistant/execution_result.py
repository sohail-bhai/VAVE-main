"""Canonical execution-result contract (Phase 2C, ADR-0001).

One semantic model for "what happened when an action ran", shared by the
guard, the agent loop, the control-plane executor, and the deterministic
command router. Before this module each layer spoke its own dialect:
booleans meaning "handled", outcome strings, ``required_steps`` inside
``agent_loop``, executor ``StepStatus`` enums. The dialects still exist
at their own boundaries; this module is the translation point between
them, so a result crossing a boundary stops being ambiguous.

Two axes, deliberately separate:

- ``status`` — what the execution layer claims happened (succeeded,
  failed, blocked by safety, waiting on approval, cancelled, dry-run,
  uncertain, unsupported, not attempted).
- ``verification`` — how strong the evidence for that claim is:
  ``verified`` (an independent check confirmed the external effect),
  ``reported`` (the tool said so), ``none`` (no evidence either way —
  the tool returned ``None``, the historical "trust me" shape).

A legacy ``None`` or truthy return therefore becomes
``SUCCEEDED``/``NONE``: the tool's implicit claim is preserved, but it
is *not* verified success, and ``recordable_success`` is False. Nothing
here upgrades a claim into evidence.

Consumers that know more (the desktop executor's per-step confirmations,
executor postconditions) pass ``verified=True`` explicitly. Speculative
verification is a bug this module is designed to make visible.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import logging
from typing import Any, Iterable, Optional

logger = logging.getLogger(__name__)


class ActionStatus(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BLOCKED = "blocked"  # safety policy refused before running
    APPROVAL_REQUIRED = "approval_required"  # held for a human decision
    CANCELLED = "cancelled"
    DRY_RUN = "dry_run"  # rehearsed/planned, nothing was executed
    UNCERTAIN = "uncertain"  # may have partially happened; cannot tell
    UNSUPPORTED = "unsupported"  # cannot be done here (not configured etc.)
    NOT_ATTEMPTED = "not_attempted"  # never ran (chain stopped earlier)


class Verification(str, Enum):
    VERIFIED = "verified"  # external effect independently confirmed
    REPORTED = "reported"  # the tool itself reported the outcome
    NONE = "none"  # no evidence (legacy None return)


# Legacy tools report failure as a leading phrase, not a type. These
# prefixes come from real return strings in the codebase
# ("Could not capture screenshot.", "Failed to send ...", swarm's
# "Agent failed." / "Agent reached maximum steps.").
_FAILURE_PREFIXES = (
    "error:", "error -", "error ", "failed", "could not", "couldn't", "unable to",
    "i could not", "i couldn't", "cannot ", "can't ", "agent failed",
    "agent reached maximum steps", "refused:", "denied:", "exception",
    "traceback", "permission denied", "access denied",
)
_CANCELLED_PREFIXES = (
    "cancelled", "canceled", "aborted", "stopped before",
)
_APPROVAL_PREFIXES = (
    "approval required", "waiting for approval", "needs approval",
    "pending approval",
)
_UNCERTAIN_PREFIXES = (
    "timed out", "timeout", "may already have", "error (uncertain)",
)
MAX_STRUCTURED_TEXT_LEN = 32768
_STRUCTURED_ENVELOPE_KEYS = frozenset({
    "status", "ok", "demo", "live", "error", "timeout", "partial",
    "uncertain", "dry_run", "cancelled", "verified", "outcome",
})
_MALFORMED_ENVELOPE_HINT_RE = None
_UNSUPPORTED_PREFIXES = (
    "not configured", "is not configured", "not available",
    "unsupported", "not installed", "no llm model available",
)


def _redact_text(text: Any) -> str:
    raw = str(text or "")
    try:
        import re as _re
        from assistant.events import _scrub_text
        cleaned = _scrub_text(raw)
        return _re.sub(
            r"(?i)\b(?:api[_ -]?key|password|passwd|access[_ -]?token|token|authorization|secret)\s*[:=]\s*[^\s,;'\"]+",
            "[redacted]",
            cleaned,
        )
    except Exception:
        return "[redacted: redaction failed]"


@dataclass(frozen=True)
class ActionResult:
    status: ActionStatus
    tool: str = ""
    summary: str = ""
    detail: str = ""
    verification: Verification = Verification.REPORTED
    effects: tuple = ()

    @property
    def ok(self) -> bool:
        return self.status is ActionStatus.SUCCEEDED

    @property
    def recordable_success(self) -> bool:
        """Safe to learn from / report as accomplished.

        Requires success *and* some evidence. A dry run, a blocked or
        approval-held action, and an evidence-free ``None`` return all
        fail this test on purpose (Phase 2C F-01).
        """
        return (self.status is ActionStatus.SUCCEEDED
                and self.verification is not Verification.NONE)

    def to_dict(self) -> dict:
        return {
            "status": self.status.value,
            "tool": self.tool,
            "summary": self.summary,
            "detail": self.detail,
            "verification": self.verification.value,
            "effects": list(self.effects),
        }


def _summary_of(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("output", "report", "summary", "message", "result", "notice"):
            text = str(value.get(key) or "").strip()
            if text:
                return _redact_text(text)[:300]
        return ""
    return _redact_text(value)[:300]


def from_legacy(tool: str, value: Any, *, dry_run: bool = False,
                verified: bool = False) -> ActionResult:
    """Adapt a legacy tool return value into an ``ActionResult``.

    Compatibility rules, in order. ``dry_run``/``verified`` are asserted
    by the caller (guard context / desktop confirmation), never guessed.
    """
    verification = Verification.VERIFIED if verified else Verification.REPORTED

    if isinstance(value, ActionResult):
        result = value
    elif isinstance(getattr(value, "action_result", None), ActionResult):
        result = value.action_result
    elif isinstance(value, dict):
        result = _from_dict(tool, value, verification)
    elif isinstance(value, bool):  # before int: bool is an int subclass
        result = ActionResult(
            ActionStatus.SUCCEEDED if value else ActionStatus.FAILED,
            tool=tool, summary="returned True" if value else "returned False",
            verification=verification)
    elif value is None:
        # The 8 legacy side-effect tools (set_volume, lock_laptop, ...)
        # return None after acting. Preserve their claim of success but
        # mark the evidence honestly: none. Not a verified success.
        result = ActionResult(
            ActionStatus.SUCCEEDED, tool=tool,
            summary="completed without a result",
            detail="tool returned None; effect not independently verified",
            verification=Verification.NONE)
    elif isinstance(value, str):
        result = _from_string(tool, value, verification)
    else:
        result = ActionResult(
            ActionStatus.SUCCEEDED, tool=tool, summary=_summary_of(value),
            verification=verification)

    if dry_run and result.status is ActionStatus.SUCCEEDED:
        result = ActionResult(
            ActionStatus.DRY_RUN, tool=result.tool, summary=result.summary,
            detail=result.detail or "dry run: no action was executed",
            verification=Verification.NONE, effects=result.effects)
    return result


def _from_dict(tool: str, value: dict, verification: Verification) -> ActionResult:
    raw_status = str(value.get("status") or "").strip().lower()
    if value.get("dry_run"):
        status = (ActionStatus.BLOCKED if value.get("blocked")
                  else ActionStatus.DRY_RUN)
        return ActionResult(status, tool=tool,
                            summary=_summary_of(value),
                            detail="dry run: no action was executed",
                            verification=Verification.NONE)
    if raw_status == "not_found":
        return ActionResult(
            ActionStatus.FAILED, tool=tool,
            summary=_summary_of(value) or "not found",
            detail=("demo mode: item not found in example fixtures" if value.get("demo") and not value.get("live") else ""),
            verification=Verification.NONE,
        )
    if value.get("demo") and not value.get("live"):
        if value.get("ok") is False:
            return ActionResult(
                ActionStatus.FAILED, tool=tool,
                summary=_summary_of(value) or _redact_text(value.get("error") or "demo operation failed")[:300],
                detail="demo mode: simulated operation failed",
                verification=Verification.NONE,
            )
        return ActionResult(
            ActionStatus.DRY_RUN, tool=tool,
            summary=_summary_of(value),
            detail="demo mode: example data only, not executed against Google",
            verification=Verification.NONE,
        )
    if raw_status in ("unsupported", "not_configured", "unavailable"):
        return ActionResult(ActionStatus.UNSUPPORTED, tool=tool,
                            summary=_summary_of(value),
                            verification=Verification.NONE)
    if raw_status in ("cancelled", "canceled") or value.get("cancelled"):
        return ActionResult(ActionStatus.CANCELLED, tool=tool,
                            summary=_summary_of(value),
                            verification=verification)
    if raw_status in ("approval_required", "pending_approval", "waiting_approval",
                      "awaiting_approval", "needs_approval", "held_for_approval") or value.get("approval_required"):
        return ActionResult(ActionStatus.APPROVAL_REQUIRED, tool=tool,
                            summary=_summary_of(value),
                            verification=Verification.NONE)
    if raw_status in ("blocked", "denied", "rejected", "needs_auth", "needs_authorization", "auth_expired", "permission_denied"):
        return ActionResult(ActionStatus.BLOCKED, tool=tool,
                            summary=_summary_of(value),
                            verification=Verification.NONE)
    if (raw_status in ("timeout", "timed_out", "uncertain", "partial")
            or value.get("timeout") or value.get("partial") or value.get("uncertain")):
        return ActionResult(ActionStatus.UNCERTAIN, tool=tool,
                            summary=_summary_of(value),
                            detail=_redact_text(value.get("detail") or value.get("reason") or "")[:300],
                            verification=Verification.NONE if value.get("uncertain") else verification)
    if raw_status in ("failed", "failure", "error", "errored", "quota_exceeded", "rate_limited"):
        return ActionResult(ActionStatus.FAILED, tool=tool,
                            summary=_summary_of(value) or _redact_text(value.get("error") or raw_status)[:300],
                            verification=verification)
    if raw_status in ("submitted", "draft_submitted"):
        # Provider accepted request, independent verification NOT confirmed.
        return ActionResult(ActionStatus.SUCCEEDED, tool=tool,
                            summary=_summary_of(value) or raw_status,
                            detail="provider accepted submission; independent verification pending",
                            verification=Verification.REPORTED)
    if raw_status == "metadata_only":
        return ActionResult(ActionStatus.SUCCEEDED, tool=tool,
                            summary=_summary_of(value) or raw_status,
                            detail="remote/metadata succeeded; local vector index unavailable",
                            verification=Verification.REPORTED)
    if "outcome" in value:  # agent_loop dialect
        return from_agent_outcome(tool, value)
    if value.get("error"):
        return ActionResult(ActionStatus.FAILED, tool=tool,
                            summary=_summary_of(value) or _redact_text(value["error"])[:300],
                            verification=verification)
    if "ok" in value:
        raw_ok = value.get("ok")
        if isinstance(raw_ok, bool):
            ok = raw_ok
        elif isinstance(raw_ok, int):
            ok = raw_ok == 1
        elif isinstance(raw_ok, str):
            norm_ok = raw_ok.strip().lower()
            if norm_ok in ("true", "1", "yes", "ok"):
                ok = True
            elif norm_ok in ("false", "0", "no"):
                ok = False
            else:
                return ActionResult(
                    ActionStatus.UNCERTAIN, tool=tool,
                    summary=_summary_of(value),
                    detail=f"malformed boolean ok={norm_ok!r}",
                    verification=Verification.NONE,
                )
        else:
            return ActionResult(
                ActionStatus.UNCERTAIN, tool=tool,
                summary=_summary_of(value),
                detail=f"malformed ok value of type {type(raw_ok).__name__}",
                verification=Verification.NONE,
            )
        return ActionResult(
            ActionStatus.SUCCEEDED if ok else ActionStatus.FAILED,
            tool=tool, summary=_summary_of(value), verification=verification)
    return ActionResult(ActionStatus.SUCCEEDED, tool=tool,
                        summary=_summary_of(value), verification=verification)


def _looks_like_malformed_envelope(value: str) -> bool:
    import re as _re
    global _MALFORMED_ENVELOPE_HINT_RE
    if _MALFORMED_ENVELOPE_HINT_RE is None:
        _MALFORMED_ENVELOPE_HINT_RE = _re.compile(
            r'^\s*\{\s*["\'](?:ok|status|error|uncertain|timeout|partial|demo|live|outcome|'
            r'cancelled|message|detail|notice|summary|result|approval|verified|indexed|uploaded)["\']\s*:'
        )
    if _MALFORMED_ENVELOPE_HINT_RE.search(value[:256]):
        return True
    # Bounded scan of head and tail for truncated/oversized JSON envelopes
    # that start with another key (e.g. {"message": "...", "ok": false}).
    tail_key_re = _re.compile(
        r'["\'](?:ok|status|error|uncertain|timeout|partial|outcome|cancelled)["\']\s*:'
    )
    window_head = value[:4096]
    window_tail = value[-4096:] if len(value) > 4096 else ""
    return bool(tail_key_re.search(window_head) or (window_tail and tail_key_re.search(window_tail)))


def _parse_structured_dict_text(value: str) -> tuple[Optional[dict], bool]:
    """Safely parse bounded JSON or Python dict strings carrying envelope keys.

    Returns ``(parsed_dict, is_malformed_envelope)``.
    """
    stripped = value.strip()
    if not stripped.startswith("{"):
        return None, False
    if len(stripped) > MAX_STRUCTURED_TEXT_LEN:
        return None, _looks_like_malformed_envelope(stripped)
    import json as _json
    import ast as _ast
    if stripped.endswith("}"):
        try:
            parsed = _json.loads(stripped)
            if isinstance(parsed, dict) and (_STRUCTURED_ENVELOPE_KEYS & set(parsed.keys())):
                return parsed, False
        except (ValueError, TypeError, RecursionError) as exc:
            logger.debug("structured result JSON parse failed: %s", type(exc).__name__)
        try:
            parsed = _ast.literal_eval(stripped)
            if isinstance(parsed, dict) and (_STRUCTURED_ENVELOPE_KEYS & set(parsed.keys())):
                return parsed, False
        except (ValueError, SyntaxError, MemoryError, RecursionError) as exc:
            logger.debug("structured result literal parse failed: %s", type(exc).__name__)
    return None, _looks_like_malformed_envelope(stripped)


def _from_string(tool: str, value: str, verification: Verification) -> ActionResult:
    parsed_dict, malformed = _parse_structured_dict_text(value)
    if parsed_dict is not None:
        return _from_dict(tool, parsed_dict, verification)
    if malformed:
        return ActionResult(
            ActionStatus.UNCERTAIN, tool=tool,
            summary=_redact_text(value.strip())[:300],
            detail="malformed structured result envelope; outcome unknown",
            verification=Verification.NONE,
        )
    text = _redact_text(value.strip())
    if not text:
        return ActionResult(ActionStatus.UNCERTAIN, tool=tool,
                            summary="empty result",
                            detail="tool returned an empty string; outcome unknown",
                            verification=Verification.NONE)
    lowered = text.lower()
    if lowered.startswith("[demo mode]"):
        return ActionResult(ActionStatus.DRY_RUN, tool=tool, summary=text[:300],
                            detail="demo mode: example data only, not executed against Google",
                            verification=Verification.NONE)
    if lowered.startswith(_CANCELLED_PREFIXES):
        return ActionResult(ActionStatus.CANCELLED, tool=tool, summary=text[:300],
                            verification=verification)
    if lowered.startswith(_APPROVAL_PREFIXES):
        return ActionResult(ActionStatus.APPROVAL_REQUIRED, tool=tool, summary=text[:300],
                            verification=Verification.NONE)
    if lowered.startswith(_UNCERTAIN_PREFIXES) or "may already have changed" in lowered or "timed out" in lowered[:120]:
        return ActionResult(ActionStatus.UNCERTAIN, tool=tool, summary=text[:300],
                            verification=verification)
    if "because google is not connected" in lowered[:160]:
        return ActionResult(ActionStatus.UNSUPPORTED, tool=tool, summary=text[:300],
                            verification=Verification.NONE)
    if lowered.startswith(_FAILURE_PREFIXES):
        return ActionResult(ActionStatus.FAILED, tool=tool, summary=text[:300],
                            verification=verification)
    # Real strings name the subject first ("Delivery is not configured.
    # Please set ..."), so unsupported phrases match near the front,
    # not only at position zero.
    if lowered.startswith(_UNSUPPORTED_PREFIXES) or any(
            phrase in lowered[:80] for phrase in _UNSUPPORTED_PREFIXES):
        return ActionResult(ActionStatus.UNSUPPORTED, tool=tool,
                            summary=text[:300], verification=Verification.NONE)
    return ActionResult(ActionStatus.SUCCEEDED, tool=tool, summary=text[:300],
                        verification=verification)


def from_agent_outcome(tool: str, reply: dict) -> ActionResult:
    """Map the agent loop's outcome dialect onto the canonical model.

    ``completed`` with desktop-confirmed steps is verified evidence;
    bare completion is the tool's own report. ``out_of_steps`` / timeout
    may have partial effects, so they are UNCERTAIN, never a success.
    """
    outcome = str(reply.get("outcome") or "").strip().lower()
    summary = _summary_of(reply)
    detail = _redact_text(reply.get("reason") or "")[:300]
    if outcome == "completed":
        verification = (Verification.VERIFIED if reply.get("verified_steps")
                        else Verification.REPORTED)
        return ActionResult(ActionStatus.SUCCEEDED, tool=tool, summary=summary,
                            verification=verification)
    if outcome in ("out_of_steps", "timeout", "timed_out", "partial"):
        return ActionResult(ActionStatus.UNCERTAIN, tool=tool, summary=summary,
                            detail=detail, verification=Verification.REPORTED)
    if outcome in ("cancelled", "canceled"):
        return ActionResult(ActionStatus.CANCELLED, tool=tool, summary=summary,
                            detail=detail, verification=Verification.REPORTED)
    if outcome in ("approval_required", "pending_approval"):
        return ActionResult(ActionStatus.APPROVAL_REQUIRED, tool=tool, summary=summary,
                            detail=detail, verification=Verification.NONE)
    if outcome in ("blocked", "denied"):
        return ActionResult(ActionStatus.BLOCKED, tool=tool, summary=summary,
                            detail=detail, verification=Verification.NONE)
    if outcome == "repeated_call_stopped":
        return ActionResult(ActionStatus.FAILED, tool=tool, summary=summary,
                            detail=detail, verification=Verification.REPORTED)
    # "failed", "error", and anything unrecognised: never a success.
    return ActionResult(ActionStatus.FAILED, tool=tool, summary=summary,
                        detail=detail, verification=Verification.REPORTED)


def from_exception(tool: str, exc: BaseException, *,
                   denied_kind: Optional[str] = None) -> ActionResult:
    """Map an exception raised during execution. Never a success."""
    name = type(exc).__name__
    if name == "Cancelled":
        status, verification = ActionStatus.CANCELLED, Verification.REPORTED
    elif denied_kind == "confirm":
        status, verification = ActionStatus.APPROVAL_REQUIRED, Verification.NONE
    elif name == "ToolDenied" or denied_kind == "policy":
        status, verification = ActionStatus.BLOCKED, Verification.NONE
    elif isinstance(exc, TimeoutError) or name in ("TimeoutExpired", "timeout"):
        status, verification = ActionStatus.UNCERTAIN, Verification.REPORTED
    else:
        status, verification = ActionStatus.FAILED, Verification.REPORTED
    return ActionResult(status, tool=tool, summary=_redact_text(exc)[:300],
                        verification=verification)


_STOP_STATUSES = frozenset({
    ActionStatus.FAILED, ActionStatus.BLOCKED, ActionStatus.APPROVAL_REQUIRED,
    ActionStatus.CANCELLED, ActionStatus.UNCERTAIN, ActionStatus.UNSUPPORTED,
})

# Public name for chain/loop policies: stop depending on a step with one
# of these statuses; later steps are NOT_ATTEMPTED, never silently run.
STOP_STATUSES = _STOP_STATUSES


@dataclass(frozen=True)
class CommandOutcome:
    """Router-level outcome: recognition kept separate from effect.

    ``handled`` — the router matched a handler (legacy bool meaning).
    ``result`` — the step's canonical effect, when the handler produced
    one through the guard/brain path; ``None`` means the handler acted
    outside those paths and its effect is unverified (verification NONE
    is synthesised by ``effective_result`` so consumers never guess).
    ``should_continue`` — the controller lifecycle flag, preserved
    exactly: only an explicit quit command sets it False.
    """

    handled: bool
    result: Optional[ActionResult] = None
    steps: tuple = field(default_factory=tuple)
    should_continue: bool = True

    @property
    def effective_result(self) -> ActionResult:
        if self.result is not None:
            return self.result
        if self.steps:
            return self.steps[-1]
        return ActionResult(
            ActionStatus.SUCCEEDED if self.handled else ActionStatus.NOT_ATTEMPTED,
            summary="handled outside the guard/brain effect path" if self.handled else "",
            verification=Verification.NONE)

    @property
    def ok(self) -> bool:
        """Every attempted step succeeded (dry-run does not count)."""
        if not self.handled:
            return False
        if self.steps:
            return all(step.status is ActionStatus.SUCCEEDED for step in self.steps)
        return self.effective_result.status is ActionStatus.SUCCEEDED

    @property
    def recordable_success(self) -> bool:
        """Safe to learn a routine from: success with evidence, no dry-run."""
        if not self.handled:
            return False
        if self.steps:
            return all(step.recordable_success for step in self.steps)
        return self.effective_result.recordable_success

    @property
    def partial(self) -> bool:
        return (any(step.status is ActionStatus.SUCCEEDED for step in self.steps)
                and any(step.status in _STOP_STATUSES for step in self.steps))

    def to_dict(self) -> dict:
        return {
            "handled": self.handled,
            "ok": self.ok,
            "recordable_success": self.recordable_success,
            "partial": self.partial,
            "should_continue": self.should_continue,
            "result": self.effective_result.to_dict(),
            "steps": [step.to_dict() for step in self.steps],
        }


def chain_outcome(steps: Iterable[ActionResult], *, handled: bool = True,
                  should_continue: bool = True) -> CommandOutcome:
    """Aggregate step results of a dependent ("then") chain."""
    return CommandOutcome(handled=handled, steps=tuple(steps),
                          should_continue=should_continue)
