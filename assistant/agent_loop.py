"""The agent loop: how one request turns into tool calls and an answer.

Moved out of ai_brain as-is (roadmap R4.2). `_agent_loop` and every
helper only it uses - step splitting, argument repair, result
verification, the stall/circuit-breaker guards, the finish checks -
live here; ai_brain re-exports every name so callers and tests that
patch `assistant.ai_brain._agent_loop` keep working (ask_ai and
run_task_step resolve the global at call time).

The model call itself (`chat_with_fallback`, `query_local_llm_chat`)
stays in ai_brain - the loop reaches it lazily through the brain module,
so tests patching the model boundary keep working and the import cycle
stays broken.
"""
from __future__ import annotations

from assistant.identity import PRODUCT

import json
import logging
import re
import time

from assistant import call_context, guard
from assistant import desktop_execution as desktop_tools
from assistant.tool_registry import (
    LLM_TOOLS,
    WEB_SERVICES,
    _has_installed_desktop_app,
    _named_web_services,
    _note_hint,
    _share_hint,
    _sign_in_hint,
    _site_hint,
)

# AVAILABLE_FUNCTIONS is accessed lazily through tool_registry to avoid
# triggering heavy imports (chromadb, etc.) at module load time.
def _available_functions():
    from assistant.tool_registry import AVAILABLE_FUNCTIONS
    return AVAILABLE_FUNCTIONS


def __getattr__(name):
    if name == "AVAILABLE_FUNCTIONS":
        return _available_functions()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
from assistant.model_selection import next_stronger_model, select_model

logger = logging.getLogger("assistant")

# The tool-call helpers live in their own module now (moved out as-is).
# Every name below still resolves from here, and agent_tools reaches back
# through this namespace at call time for the brain, the model picker and
# the step splitter, so tests patching assistant.agent_loop.<name> see
# exactly the calls they always did.
from assistant.agent_tools import (  # noqa: E402,F401
    INSPECTION_TOOLS,
    STEP_SYSTEM_NOTE,
    UNTRUSTED_SOURCES,
    _ACTION_WORDS,
    _ALLOWED_PARAMS,
    _balanced_json_objects,
    _CLICK_TOOLS,
    _FAILURE_OPENER,
    _MAX_COMPLETION_PUSHES,
    _PATH_ARGUMENT_TOOLS,
    _REPEAT_LIMIT,
    _REQUIRED_PARAMS,
    _STALL_LIMIT,
    _STEP_SPLIT,
    _brain,
    _describe_performed,
    _extract_tool_calls_from_text,
    _focus_title,
    _looks_empty,
    _looks_like_tool_syntax,
    _missing_required_arguments,
    _offered_tool_names,
    _only_inspects,
    _prune_conversation_context,
    _remaining_work,
    _repair_named_path,
    _runnable_tool_calls,
    _result_ok,
    _stuck_message,
    _tool_result_text,
    _tool_pairs,
    _tool_syntax_names,
    _unexpected_arguments,
    _verify_tool_result,
    _web_service_name,
    _web_service_url,
    _wrap_untrusted,
    reply_text,
    split_steps,
    strip_tool_syntax,
)


def _resolve_scoped(resolve_secrets, args, capability):
    """Call a secret resolver with its capability when it accepts one.

    The signature decides (Phase 2G L5): retrying unscoped after a TypeError
    could mask a genuine internal TypeError and silently widen scope.
    Legacy one-argument resolvers (tests, injected clients) still work.
    """
    import inspect
    try:
        params = inspect.signature(resolve_secrets).parameters
    except (TypeError, ValueError):
        params = {}
    if "capability" in params or any(
            p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return resolve_secrets(args, capability=capability)
    return resolve_secrets(args)


class StepCancelled(Exception):
    """The control plane stopped this step part-way through."""


_WINDOW_SCOPED_TOOLS = frozenset({
    "get_clickable_elements", "click_element", "choose_from_list",
    "find_and_click_text", "type_text",
})
_FOREGROUND_TOOLS = frozenset({
    "read_screen", "analyze_screen", "click_at", "double_click_at",
    "right_click_at", "press_key", "press_hotkey", "scroll", "drag_and_drop",
})


def _opened_window(tool, args, result):
    """Use the window that the desktop launcher actually verified."""
    text = str(result or "")
    if tool == "open_app":
        verified = re.search(r"\(Verified active window: '(.+)'\)\.?$", text)
        if verified:
            return verified.group(1)
        if "(switched to existing active window)" in text:
            return str(args.get("app_name", "")).strip()
    if tool == "focus_window" and text.startswith("Focused the window '"):
        return text.removeprefix("Focused the window '").removesuffix("'.")
    return ""

def _agent_loop(conversation, extra_messages=None, auto_confirm=False, max_steps=12,
                should_continue=None, authorize=None, resolve_secrets=None,
                tools=None, return_details=False):
    """Budget-scoped entry (Phase 2E, ADR-0003): the interactive agent is
    an orchestrator kind — it cannot nest inside itself, and every model/
    tool call it makes spends from the root request's shared budget.
    Exhaustion becomes the honest stopped outcome, not an exception."""
    try:
        with call_context.orchestration_scope("agent"):
            return _agent_loop_body(
                conversation, extra_messages=extra_messages,
                auto_confirm=auto_confirm, max_steps=max_steps,
                should_continue=should_continue, authorize=authorize,
                resolve_secrets=resolve_secrets, tools=tools,
                return_details=return_details)
    except call_context.BudgetExceeded as error:
        logger.info("[agent] orchestration budget stopped the loop: %s", error)
        output = f"Stopped: {error}."
        if return_details:
            return {"outcome": "failed", "output": output,
                    "reason": str(error), "tools": [], "steps": 0,
                    "verified_steps": []}
        return output


def _agent_loop_body(conversation, extra_messages=None, auto_confirm=False, max_steps=12,
                should_continue=None, authorize=None, resolve_secrets=None,
                tools=None, return_details=False):
    """Run the tool-calling loop over `conversation`, which is mutated in place.

    `extra_messages` are injected into the payload just before the latest user
    message without being stored in the caller's history, so retrieved memories
    never accumulate in short-term memory.

    `auto_confirm` (Phase 2D, F-08) suppresses only the model's
    conversational permission questions; it grants no authority —
    every tool still executes through `guard.call` under the caller's
    origin policy.

    `should_continue` is checked between model turns and before every tool
    call, so a long task can be stopped without waiting for it to finish.
    `authorize(tool_name)` returns `(allowed, reason)`; a refused tool is
    reported back to the model rather than run. `resolve_secrets` turns
    `secret://name` in the model's arguments into the real value at the moment
    the tool runs, so the credential is never in the model's context.

    Returns the model's final text, or None if the local brain is unreachable.
    """
    previous_tool_calls_repr = None

    # Chosen once from what was actually asked, then kept for the whole task.
    # Re-deciding each step would swap models mid-task, and Ollama unloads one
    # to load the other - the task would spend longer switching than thinking.
    latest_request = next((str(m.get("content") or "")
                           for m in reversed(conversation)
                           if m.get("role") == "user"), "")
    from assistant.personality import guidance
    style = guidance(latest_request)
    model_name = select_model(latest_request)

    # A compound request is easier to finish when its parts are named. Small
    # models treat "open netflix and open any profile" as one thing and stop
    # after the first half, so the steps go in as a checklist the model has to
    # work through.
    # Resolve unambiguous self-corrections once using the shared parser so
    # both planning and deterministic pre-dispatch validation agree.
    from assistant.command_chain import resolve_correction
    from assistant.agent_tools import contradicts_discarded, discarded_targets_for
    resolved_request, discarded_clauses = (
        resolve_correction(latest_request) if tools is not False else (latest_request, [])
    )
    discarded_targets = discarded_targets_for(resolved_request, discarded_clauses)
    planned_steps = split_steps(resolved_request) if (tools is not False and resolved_request) else []
    desktop_window = ""
    # Injected per turn rather than appended to history: the checklist belongs
    # to this request only, and short-term memory should not carry it into the
    # next one.
    injected = list(extra_messages or [])
    if discarded_clauses:
        if not resolved_request:
            injected.append({
                "role": "system",
                "content": (
                    "The user cancelled or discarded the preceding instruction "
                    f"({'; '.join(discarded_clauses)}). Do NOT call any tools; "
                    "briefly confirm nothing was done."
                ),
            })
            tools = False
        else:
            injected.append({
                "role": "system",
                "content": (
                    "The user corrected their request. Discarded (do NOT execute): "
                    f"{'; '.join(discarded_clauses)}. Active request: {resolved_request}."
                ),
            })
    rehearsing = guard.dry_run_active()
    desktop = None
    desktop_used = False
    confirmed = []
    if not rehearsing and len(planned_steps) > 1 and desktop_tools.supported():
        desktop = desktop_tools.DesktopExecution()
        desktop.bind(desktop_tools.foreground_handle())
        offered = _offered_tool_names(tools)
        desktop_used = (
            (offered is None or bool(desktop_tools.DESKTOP_TOOLS & offered))
            and not re.search(r"\b(?:browser|website|web page)\b|https?://|\.com\b", latest_request, re.I)
            and any(re.match(r"^(?:click|press|type|focus)\s+", item, re.I) for item in planned_steps)
        )
    if rehearsing:
        injected.append({
            "role": "system",
            "content": (
                "REHEARSAL MODE IS ACTIVE. Plan with available local reads, and treat "
                "dry_run=true results as simulated. Call each relevant tool at most "
                "once and summarize the proposed actions under 'DRY RUN'."
            ),
        })
    if tools is not False:
        site_hint = _site_hint(latest_request)
        if site_hint:
            injected.append(site_hint)
        note_hint = _note_hint(latest_request)
        if note_hint:
            injected.append(note_hint)
        share_hint = _share_hint(latest_request)
        if share_hint:
            injected.append(share_hint)
        sign_in_hint = _sign_in_hint(latest_request)
        if sign_in_hint:
            injected.append(sign_in_hint)
    if len(planned_steps) > 1:
        injected.append({
            "role": "system",
            "content": (
                "This request has "
                f"{len(planned_steps)} steps:\n"
                + "\n".join(f"{i}. {step}" for i, step
                            in enumerate(planned_steps, 1))
                + "\nCarry them out in order, one tool call at a time. After "
                "each one, look at the result and start the next step. "
                "If a step requires user sign-in, login credentials, or is blocked, "
                "stop tool calling immediately and explain plainly to the user what is needed."
            ),
        })

    # How many tools actually ran, and whether the turn has already been pushed
    # once for stopping short. Both feed the check at the end of the loop.
    tools_run = 0
    nudged = False
    chat_nudged = False
    # A tool call written as plain text gets one chance to be written
    # properly before the user is told, in words, that nothing ran.
    syntax_pushed = False
    # Work the model tried to have done that could not run at all. A turn
    # that ends with work in this state is failed, not completed - it used
    # to be recorded as done while the user was told "nothing happened".
    unrunnable = False
    said_is_failure = False
    repeats = 0
    # Every tool actually executed, in order, so the finish check can be told
    # what was really done rather than what the model says it did.
    performed = []
    # Whether each of those calls worked, so "done" can require evidence.
    verified = []
    # Consecutive failures per tool, and the ones already warned about.
    attempts = {}
    # Approval refusals per tool. A denied call used to bypass the stall guard
    # entirely, so a headless run asked for `write_file`, could not answer its
    # own spoken prompt, and retried it until the step budget ran out.
    denials = {}
    stall_warned = set()
    completion_pushes = 0
    # Identical-args circuit breaker: how many times each exact call was
    # attempted (executed or served from cache), and the one real result
    # worth serving back. get_weather({'city': ''}) ran fifteen times in a
    # row in the usefulness eval and a screenshot twelve, because the old
    # guard only ever nudged and never refused.
    dup_counts = {}
    dup_prev = {}
    # The last thing a look returned, and whether anything has been done since
    # - together they say whether the last action actually did something.
    last_look = None
    acted_since_look = False
    said = ""

    def _keep_going():
        call_context.check_cancelled()
        if should_continue is not None and not should_continue:
            raise StepCancelled("Stopped part-way.")

    def pending_step():
        return planned_steps[len(confirmed)] if len(confirmed) < len(planned_steps) else ""

    def desktop_blocked(reason, step):
        progress = f"I verified {len(confirmed)} of {len(planned_steps)} steps." if confirmed else ""
        remaining = f" Still to do: {pending_step()}." if pending_step() else ""
        output = " ".join(part for part in (progress, str(reason), remaining.strip()) if part)
        if return_details:
            return {
                "outcome": "failed", "output": output, "reason": str(reason),
                "tools": [name for name, _ in performed], "steps": step + 1,
                "verified_steps": list(confirmed),
            }
        return output

    for step in range(max_steps):
        _keep_going()
        _budget = call_context.current_budget()
        if _budget is not None and _budget.deadline_exceeded():
            reason = "orchestration deadline exceeded"
            if return_details:
                return {"outcome": "failed",
                        "output": f"Stopped: {reason}.",
                        "reason": reason,
                        "tools": [p[0] for p in performed],
                        "steps": step + 1,
                        "verified_steps": list(confirmed)}
            return f"Stopped: {reason}."
        if desktop_used and time.monotonic() >= desktop.deadline:
            return desktop_blocked("The desktop task reached its time limit.", step)

        # Inject dynamic context into the payload without mutating history, pruning older inspection outputs
        current_messages = _prune_conversation_context(conversation)
        step_offered = _offered_tool_names(tools)
        if (tools is not None and current_messages
                and current_messages[0].get("role") == "system"
                and str(current_messages[0].get("content") or "").startswith(f"You are {PRODUCT},")):
            from assistant.brain_prompts import get_system_prompt_for_tools
            current_messages[0] = {
                "role": "system",
                "content": get_system_prompt_for_tools(step_offered or []),
            }
        if current_messages and current_messages[0].get("role") == "system":
            system = current_messages[0].get("content") or ""
            if system.startswith(f"You are {PRODUCT},"):
                current_messages[0] = {"role": "system", "content": system + "\n" + style}
        for extra in injected:
            current_messages.insert(-1, extra)
        if auto_confirm:
            # Phase 2D (F-08): auto_confirm is conversational ONLY — it
            # tells the model not to ask permission in chat. It never
            # bypassed the guard: hard-deny, capability grants, origin
            # policy, taint confirmation and stored approvals still
            # decide every tool call (agent_loop executes via
            # guard.call). The text used to claim a "CRITICAL EXCEPTION"
            # existed; it now states the real authority split.
            current_messages.insert(-1, {"role": "system", "content": (
                "You are executing a routine step: do not ask conversational "
                "permission questions ('Shall I proceed?'); proceed with this "
                "step's tool calls. The safety guard and approval system "
                "still decide what may run - a refusal there is final: "
                "report it and stop rather than retrying.")})

        brain = _brain()
        try:
            if desktop:
                with desktop.scope():
                    message = brain.chat_with_fallback(current_messages, model=model_name,
                                                       tools=tools)
            else:
                message = brain.chat_with_fallback(current_messages, model=model_name,
                                                   tools=tools)
        except brain.OllamaInferenceTimeout as error:
            _keep_going()
            reason = str(error)
            if desktop_used:
                return desktop_blocked(reason, step)
            if return_details:
                return {"outcome": "error", "output": reason, "reason": reason,
                        "tools": [name for name, _ in performed], "steps": step + 1}
            return reason

        _keep_going()
        if not message:
            return None

        # Guard against the model leaking its own system prompt as the response.
        # Small models sometimes echo instructions instead of answering.
        _msg_content = str(message.get("content", ""))
        if _msg_content and ("CRITICAL RULE" in _msg_content
                             or "NEVER ask for permission" in _msg_content
                             or f"You are {PRODUCT}" in _msg_content
                             or "You are VAVE" in _msg_content):
            logger.info("[VAVE] Model leaked system prompt; retrying with fresh context.")
            conversation.append({
                "role": "system",
                "content": (
                    "You leaked your own instructions as a reply. "
                    "Stop doing that. Answer the user's question directly "
                    "with a short, friendly sentence. No tool calls, no "
                    "explanations about rules."
                ),
            })
            continue

        # Append Assistant's response to history
        conversation.append(message)

        # A turn may only run the tools it actually offered: `tools=False`
        # is chat, and a greeting routes with an empty set. Whatever the
        # model writes back, a turn that offered nothing dispatches nothing.
        offered = _offered_tool_names(tools)

        # Check if the LLM decided to call a tool, or emitted a markdown/json tool call in text
        if offered and ("tool_calls" not in message or not message["tool_calls"]):
            extracted_calls = [call for call in
                               _extract_tool_calls_from_text(message.get("content", ""))
                               if call["function"]["name"] in offered]
            if extracted_calls:
                message["tool_calls"] = extracted_calls
            elif _looks_like_tool_syntax(_msg_content) and not syntax_pushed:
                # Qwen sometimes writes the call as plain text in a shape
                # that cannot be run. One nudge towards a usable form - the
                # same second chance the prompt-leak guard gives - and if it
                # happens again the reply path turns it into a clear error
                # instead of speaking the JSON to the user.
                syntax_pushed = True
                logger.info("[VAVE] Model wrote a tool call as text; asking for a usable form.")
                conversation.append({
                    "role": "system",
                    "content": (
                        "You wrote a tool call as plain text and it could not "
                        "be read or run, so nothing happened. Either make the "
                        "tool call properly or answer the user in words."
                    ),
                })
                continue

        # What can actually run: the shape must be readable and the name one
        # of the offered tools. Everything else is dropped - a malformed call
        # used to raise TypeError right here - and counts as work that did
        # not happen.
        runnable_calls, dropped_calls = _runnable_tool_calls(
            message.get("tool_calls"), offered)
        if dropped_calls:
            unrunnable = True
            logger.info("[VAVE] %d tool call(s) could not be read or were "
                        "not offered this turn; not run.", len(dropped_calls))
        if runnable_calls:
            message["tool_calls"] = runnable_calls
        else:
            message.pop("tool_calls", None)

        if "tool_calls" in message and message["tool_calls"]:
            current_tool_calls_repr = str(message["tool_calls"])
            if current_tool_calls_repr == previous_tool_calls_repr:
                repeats += 1
            else:
                repeats = 1
            previous_tool_calls_repr = current_tool_calls_repr

            # Looking twice in a row is how the work is actually done: click,
            # then list the page again to see what changed. Treating that as a
            # loop is what ended chained tasks after their first action, so
            # only a real stall - the same acting call several times over -
            # counts, and even then the answer is to try another way rather
            # than to give up.
            desktop_calls = desktop and all(
                call["function"]["name"] in desktop_tools.DESKTOP_TOOLS for call in message["tool_calls"]
            )
            if repeats >= _REPEAT_LIMIT and not desktop_calls and not _only_inspects(message["tool_calls"]):
                logger.info("[VAVE] Same action %d times; asking for another route.",
                            repeats)
                conversation.append({
                    "role": "system",
                    "content": (
                        "That exact call has run several times and the state is "
                        "not changing. Do not repeat it. Look at what is "
                        "actually there now (`browser_elements`, "
                        "`get_clickable_elements`, `list_windows` or "
                        "`read_screen`) and take a different action towards the "
                        "goal."
                    ),
                })
                repeats = 0
                continue

            stalled = None
            for tool_call in message["tool_calls"]:
                func_name = tool_call["function"]["name"]
                args_dict = tool_call["function"].get("arguments", {})

                _keep_going()

                managed = desktop is not None and func_name in desktop_tools.DESKTOP_TOOLS
                if desktop and func_name in desktop_tools.UNSCOPED_ACTIONS:
                    return desktop_blocked("That action has no verified target in the current desktop task.", step)
                if managed:
                    desktop_used = True
                elif desktop_window and func_name in _WINDOW_SCOPED_TOOLS:
                    if not args_dict.get("window_title"):
                        args_dict = {**args_dict, "window_title": desktop_window}
                elif desktop_window and func_name in _FOREGROUND_TOOLS:
                    active = _focus_title()
                    if desktop_window.casefold() != str(active or "").strip().casefold():
                        conversation.append({
                            "role": "tool", "name": func_name,
                            "content": (f"FAILED: '{desktop_window}' is no longer in focus. "
                                        "Focus that window and inspect it again before acting."),
                        })
                        continue

                if authorize is not None and (
                    not rehearsing or guard.dry_run_executes_read(func_name, args_dict)
                ):
                    allowed, refusal = authorize(func_name)
                    if not allowed:
                        logger.info(f"Tool {func_name} not authorised: {refusal}")
                        conversation.append({
                            "role": "tool",
                            "content": f"Not allowed: {refusal}",
                            "name": func_name
                        })
                        continue

                if func_name in _available_functions():
                    func_to_call = _available_functions()[func_name]
                    logger.info("[VAVE tool requested] %s", func_name)

                    args_dict = _repair_named_path(
                        func_name, args_dict,
                        latest_request or "")
                    unexpected = _unexpected_arguments(func_name, args_dict)
                    if unexpected:
                        allowed = sorted(_ALLOWED_PARAMS.get(func_name, ()))
                        # Not `message`: that name holds the assistant message
                        # and is read again in later turns.
                        failure = (
                            f"FAILED: {func_name} has no argument "
                            f"{', '.join(unexpected)}. Nothing was done. "
                            f"Its arguments are: {', '.join(allowed) or 'none'}. "
                            f"Call it again with those, or use the tool that "
                            f"actually does the job."
                        )
                        logger.info("[VAVE] %s called with unexpected %s",
                                    func_name, ", ".join(unexpected))
                        conversation.append({"role": "tool",
                                             "content": failure,
                                             "name": func_name})
                        continue

                    missing = _missing_required_arguments(func_name, args_dict)
                    if missing:
                        failure = (
                            f"FAILED: {func_name} needs "
                            f"{', '.join(missing)}. Call it again with "
                            f"{', '.join(missing)} filled in."
                        )
                        logger.info("[VAVE] %s called without %s",
                                    func_name, ", ".join(missing))
                        conversation.append({"role": "tool",
                                             "content": failure,
                                             "name": func_name})
                        continue

                    try:
                        if resolve_secrets is not None and not rehearsing:
                            try:
                                from assistant.control.capabilities import capability_for_tool
                                tool_cap = capability_for_tool(func_name)
                            except Exception:
                                tool_cap = ""
                            args_dict = _resolve_scoped(resolve_secrets, args_dict, tool_cap)
                        focus_before = (_focus_title()
                                        if func_name in _CLICK_TOOLS else None)
                        args_dict = guard.coerce_args(func_to_call, args_dict)

                        before = ()
                        previous_text = None
                        expected = pending_step()
                        if managed and not expected and func_name not in INSPECTION_TOOLS:
                            raise desktop_tools.DesktopBlocked("All requested desktop steps are already verified.")
                        if managed and func_name in desktop_tools.INPUT_TOOLS:
                            if not desktop.accepts(args_dict.get("window_title")):
                                raise desktop_tools.DesktopBlocked(
                                    "That input targets a different window from the current step.")
                            if authorize is not None:
                                allowed, reason = authorize("get_clickable_elements")
                                if not allowed:
                                    raise desktop_tools.DesktopBlocked(reason)
                            before = desktop.observe()
                            if func_name == "type_text":
                                previous_text = desktop.focused_text()
                            label = args_dict.get("name") or args_dict.get("target_text")
                            if label is not None and not desktop_tools.find_control(before, label):
                                raise desktop_tools.DesktopBlocked(f"'{label}' is not visible in the task window.")
                        matches = managed and desktop_tools.matches_step(expected, func_name, args_dict, before)
                        if not matches and discarded_targets:
                            conflict = contradicts_discarded(func_name, args_dict, discarded_targets)
                            if conflict:
                                logger.info("[VAVE] %s", conflict)
                                performed.append((func_name, args_dict))
                                verified.append(False)
                                conversation.append({"role": "tool", "content": conflict, "name": func_name})
                                continue
                        if managed and func_name in desktop_tools.SELECT_TOOLS | desktop_tools.CLOSE_TOOLS and not matches:
                            raise desktop_tools.DesktopBlocked(
                                "The proposed window action is outside the current step.")
                        if (managed and func_name in desktop_tools.INPUT_TOOLS
                                and re.match(r"^(?:please\s+)?(?:click|select|choose|press|type)\s+", expected, re.I)
                                and not matches):
                            raise desktop_tools.DesktopBlocked("The proposed input does not match the current step.")

                        # Identical-args circuit breaker. A call repeated with
                        # exactly the same arguments cannot learn anything new,
                        # so the second attempt is not executed: the first
                        # result is served back with a note, and the third
                        # attempt is refused outright with the task answered
                        # in text. A look that follows an action is exempt -
                        # click, then list the page again is how a change is
                        # verified, and that look must really run.
                        signature = (func_name, str(sorted(
                            (args_dict or {}).items(), key=str)))
                        if managed and before:
                            signature += (desktop.screen,)
                        if func_name in INSPECTION_TOOLS and acted_since_look:
                            dup_counts.pop(signature, None)
                        dup_counts[signature] = dup_counts.get(signature, 0) + 1
                        if dup_counts[signature] >= 3:
                            last_done = performed[-1][0] if performed else "none"
                            refusal = (
                                f"I stopped rather than repeat `{func_name}` "
                                "with exactly the same arguments a third time; "
                                "repeating it could not change anything. The "
                                f"last action attempted was `{last_done}`. "
                                "Tell me a bit more about what you want, or do "
                                "that step yourself and I will pick it up."
                            )
                            logger.info("[VAVE] %s refused: identical args "
                                        "attempted %d times.", func_name,
                                        dup_counts[signature])
                            if return_details:
                                return {
                                    "outcome": "repeated_call_stopped",
                                    "output": refusal,
                                    "tools": [p[0] for p in performed],
                                    "steps": step + 1,
                                    "reason": (
                                        f"{func_name} attempted three times "
                                        "with identical arguments."),
                                }
                            return refusal
                        if dup_counts[signature] == 2:
                            cached = dup_prev.get(signature)
                            if cached:
                                logger.info("[VAVE] %s with identical args "
                                            "served from cache instead of "
                                            "running again.", func_name)
                                stalled = func_name
                                conversation.append({
                                    "role": "tool",
                                    "content": _wrap_untrusted(func_name, (
                                        cached
                                        + f"\n\n[You already ran {func_name} "
                                        "with exactly these arguments; that is "
                                        "the result above. Do not repeat it - "
                                        "use the result, or take a different "
                                        "action towards the goal.]")),
                                    "name": func_name,
                                })
                                continue
                        if managed:
                            result = desktop.dispatch(func_name, func_to_call, args_dict)
                        else:
                            result = guard.call(func_to_call,
                                                _tool_name=func_name, **args_dict)
                        result = _verify_tool_result(func_name, args_dict, result)
                        tools_run += 1
                        performed.append((func_name, args_dict))
                        ok = _result_ok(result)
                        if managed and func_name not in INSPECTION_TOOLS:
                            effect = (func_name in desktop_tools.SELECT_TOOLS
                                      or (func_name in desktop_tools.CLOSE_TOOLS
                                          and desktop_tools.window_identity(desktop.window.handle) is None))
                            if ok and func_name in desktop_tools.INPUT_TOOLS:
                                if authorize is not None:
                                    allowed, reason = authorize("get_clickable_elements")
                                    if not allowed:
                                        raise desktop_tools.DesktopBlocked(reason)
                                if func_name == "type_text":
                                    text = desktop.focused_text()
                                    effect = bool(text and text != previous_text and args_dict.get("text") in text)
                                else:
                                    after = desktop.observe()
                                    effect = bool(after and desktop_tools.changed(before, after))
                            ok = bool(ok and matches and effect)
                            if ok:
                                confirmed.append(expected)
                                if func_name in desktop_tools.CLOSE_TOOLS:
                                    desktop.window = None
                                    desktop.controls = ()
                            else:
                                result = f"Failed to verify '{expected}': {result}"
                        elif managed and func_name == "take_screenshot" and ok and matches:
                            # A returned file is the observable result of a screenshot.
                            from pathlib import Path
                            path = str(result or "").splitlines()[0].strip() if result else ""
                            ok = bool(path and Path(path).is_file())
                            if ok:
                                confirmed.append(expected)
                        verified.append(ok)

                        # If an app was opened or window focused, allow OS window manager to settle input focus
                        if func_name in ("open_app", "focus_window"):
                            time.sleep(0.3)

                        # Different arguments each time is still a loop when
                        # none of them work. Only a success resets the
                        # count, so a series of misses eventually stops.
                        # (Identical arguments are handled by the circuit
                        # breaker above, before the call can run again.)
                        if func_name not in INSPECTION_TOOLS:
                            attempts[func_name] = (0 if ok
                                                   else attempts.get(func_name, 0) + 1)
                            if (attempts[func_name] >= _STALL_LIMIT
                                    and func_name not in stall_warned):
                                stall_warned.add(func_name)
                                stalled = func_name
                            if attempts[func_name] >= _STALL_LIMIT + 2:
                                logger.info(
                                    "[VAVE] %s failed %d times in a row; "
                                    "stopping with an honest report.",
                                    func_name, attempts[func_name])
                                return _stuck_message(latest_request, performed,
                                                      func_name,
                                                      attempts[func_name])
                        result_str = _tool_result_text(result)
                        if ok and not managed and len(planned_steps) > 1:
                            verified_window = _opened_window(func_name, args_dict, result)
                            if verified_window:
                                desktop_window = verified_window
                            elif func_name == "close_window":
                                desktop_window = ""

                        if len(result_str) > 2000:
                            result_str = result_str[:2000] + "... [TRUNCATED DUE TO LENGTH]"

                        # A click that did not open anything looks exactly like
                        # progress from inside the model's context. Compare the
                        # focused window before and after, and say which it was.
                        if focus_before is not None and ok:
                            focus_after = _focus_title()
                            if focus_after and focus_after != focus_before:
                                result_str += (f"\n\n[Focus moved: '{focus_before}' "
                                               f"-> '{focus_after}'.]")
                            elif focus_after:
                                # Only an observation: a click inside one window
                                # can succeed without the title changing, so
                                # this must not be read as "it failed".
                                result_str += (
                                    f"\n\n[Focus unchanged: still '{focus_after}'. "
                                    "Look at the screen before repeating that "
                                    "click; if nothing changed, try another "
                                    "row or `choose_from_list`.]"
                                )

                        # A click that changed nothing is the commonest way a
                        # task goes quietly wrong: the page comes back
                        # identical and the model reads it as progress. Say so
                        # plainly instead, while the model can still try
                        # something else.
                        if func_name in INSPECTION_TOOLS:
                            if (last_look is not None
                                    and last_look == (func_name, result_str)
                                    and acted_since_look):
                                result_str += (
                                    "\n\n[Nothing changed since your last "
                                    "action. It did not work. Do not repeat "
                                    "it - try a different element, or say "
                                    "what is blocking you.]")
                            last_look = (func_name, result_str)
                            acted_since_look = False
                        else:
                            acted_since_look = True

                        # The one real result of this exact call is what gets
                        # served back if the model tries the same call again.
                        dup_prev[signature] = result_str

                        result_str = _wrap_untrusted(func_name, result_str)

                        conversation.append({
                            "role": "tool",
                            "content": result_str,
                            "name": func_name
                        })

                        # An installed app that exposes nothing to automation
                        # still has pixels: read them, or click by OCR text.
                        # Only a request with no desktop app falls back to the
                        # site, because the user wants the app used.
                        if (func_name == "get_clickable_elements"
                                and _looks_empty(result_str)):
                            site_url = _web_service_url(latest_request)
                            if site_url and _has_installed_desktop_app(
                                    _web_service_name(latest_request) or ""):
                                conversation.append({
                                    "role": "system",
                                    "content": (
                                        "That app listed no usable controls. "
                                        "It is still the app to use: call "
                                        "`read_screen()` to see its text, then "
                                        "`find_and_click_text(text)` on the "
                                        "button or item you need. Do not open "
                                        "the website."
                                    ),
                                })
                            elif site_url:
                                conversation.append({
                                    "role": "system",
                                    "content": (
                                        "That app listed no usable controls, "
                                        f"so it cannot be driven. Open the site "
                                        f"instead with `browse('{site_url}')`, "
                                        "then `browser_elements()` and "
                                        "`browser_click`."
                                    ),
                                })

                        # If waiting for login timed out still on the sign-in page, inform user immediately
                        if func_name == "browser_wait_for_login" and "Still on the sign-in page" in result_str:
                            logger.info("[VAVE] browser_wait_for_login completed without sign-in; informing user.")
                            blocked_msg = "I opened the page, but signing in is required to continue. Please log in directly in the browser window, then ask me again."
                            if return_details:
                                return {
                                    "outcome": "failed",
                                    "output": blocked_msg,
                                    "reason": blocked_msg,
                                    "tools": [p[0] for p in performed],
                                    "steps": step + 1,
                                }
                            return blocked_msg

                    except call_context.Cancelled:
                        raise
                    except desktop_tools.DesktopBlocked as e:
                        return desktop_blocked(e, step)
                    except (guard.ToolDenied, PermissionError) as e:
                        logger.info(f"Tool {func_name} denied: {e}")
                        denials[func_name] = denials.get(func_name, 0) + 1
                        if denials[func_name] >= 2:
                            return (
                                f"I could not finish '{latest_request}': "
                                f"`{func_name}` needs your approval, and I "
                                f"cannot ask for it in this run. Ask me to do "
                                f"it while I am listening and say yes when I "
                                f"ask, or do that step yourself."
                            )
                        conversation.append({
                            "role": "tool",
                            "content": (
                                f"Denied by safety guard: {e} Nothing was "
                                f"done. Do not repeat this call: it needs the "
                                f"user's approval, which this session cannot "
                                f"give. Tell the user that plainly."
                            ),
                            "name": func_name
                        })
                    except Exception as e:
                        logger.info(f"Error executing tool {func_name}: {e}")
                        conversation.append({
                            "role": "tool",
                            "content": f"Failed: {e}",
                            "name": func_name
                        })
                else:
                    logger.info(f"LLM tried to call unknown tool: {func_name}")
                    conversation.append({
                        "role": "tool",
                        "content": f"Tool {func_name} does not exist.",
                        "name": func_name
                    })
            if stalled:
                logger.info("[VAVE] %s has run repeatedly without changing "
                            "anything; asking for another route.", stalled)
                # The model has now failed at the same spot several times.
                # Before telling it to try harder, give the work to a stronger
                # model when one is configured and can run: that is the
                # difference between a task finishing and failing on a model
                # that cannot hold the screen state.
                stronger = next_stronger_model(model_name)
                if stronger:
                    logger.info("[VAVE] escalating %s -> %s after %s stalled.",
                                model_name, stronger, stalled)
                    model_name = stronger
                    conversation.append({
                        "role": "system",
                        "content": (
                            f"A stronger model is now handling this step. "
                            f"`{stalled}` kept failing, so re-read the screen "
                            f"before acting: `get_clickable_elements`, "
                            f"`read_screen` or `list_windows`, then take a "
                            f"different route to the goal."
                        ),
                    })
                conversation.append({
                    "role": "system",
                    "content": (
                        f"`{stalled}` has now failed several times and the "
                        "goal is no closer. Stop "
                        "calling it. Look at what is actually on screen now "
                        "and either act on a different element or tell the "
                        "user plainly what is blocking you. If the target is "
                        "text inside a browser or a web-based app, UI "
                        "Automation cannot see the page - use "
                        "find_and_click_text with the visible text and "
                        "window_title instead."
                    ),
                })
                stalled = None

            # After executing all tools in this step, loop continues to ask LLM what's next
            continue

        # No tool calls means the model answered in words. Usually that ends the
        # turn - but an instruction answered with a question is not an answer.
        # Measured: "undo what I just did" came back as "I need to know which
        # action you want to undo", and "make the notepad window go away"
        # focused the window then asked what to do next. Both had press_key and
        # close_window on the menu. So the turn gets one push back before it is
        # allowed to end, and if the model insists, its words stand.
        # What the user hears is words or a clear error - never the raw JSON
        # of a tool call (see agent_tools.reply_text).
        content_now = str(message.get("content") or "")
        said = reply_text(content_now)
        if (_looks_like_tool_syntax(content_now)
                and not strip_tool_syntax(content_now)):
            said_is_failure = True

        # If model reports that it is blocked by user sign-in, authentication, or external action,
        # return immediately instead of pushing into an impossible loop
        lower_said = said.lower()
        blocked_on_user = any(w in lower_said for w in (
            "sign in", "sign-in", "log in", "login", "password", "credentials",
            "authenticate", "not logged in", "need to log in", "please log in"
        ))
        if blocked_on_user:
            logger.info("[VAVE] Task is blocked waiting on user sign-in/action: %s", said)
            if return_details:
                return {
                    "outcome": "failed",
                    "output": said,
                    "reason": said,
                    "tools": [p[0] for p in performed],
                    "steps": step + 1,
                }
            return said
        if not offered and not said.strip() and not chat_nudged:
            chat_nudged = True
            unrunnable = False
            logger.info("[VAVE] Empty/tool-only reply on no-tools turn; requesting plain text once.")
            conversation.append({
                "role": "system",
                "content": (
                    "No tools are available for this turn. "
                    "Answer the user directly in plain conversational text."
                ),
            })
            continue
        if not nudged and offered and _stopped_short(latest_request, said,
                                                     tools_run):
            nudged = True
            logger.info("[VAVE] Model stopped short of the goal; pushing once.")
            conversation.append({
                "role": "system",
                "content": (
                    "That did not finish the request. You have tools for this "
                    "and you can look at the machine yourself, so do not ask "
                    "the user - call `list_windows`, `get_clickable_elements` "
                    "or `read_screen` to find out, then act. Carry out the "
                    "request now with the tools you have."
                ),
            })
            continue

        # "Open Netflix and pick a profile" used to end here: Netflix opened,
        # the model said so, and the second half was never attempted. A
        # request made of several actions is only over when every one of them
        # has been carried out, so the remaining work is named and handed back.
        if offered and completion_pushes < _MAX_COMPLETION_PUSHES:
            remaining = (pending_step() if desktop_used
                         else _remaining_work(latest_request, performed, model_name, verified))
            if remaining:
                completion_pushes += 1
                logger.info("[VAVE] Request not finished yet: %s", remaining)
                conversation.append({
                    "role": "system",
                    "content": (
                        f"The request is not finished. Still to do: {remaining}\n"
                        "Do it now with your tools. Look first if you need to "
                        "(`browser_elements` for a web page, "
                        "`get_clickable_elements` or `list_windows` on the "
                        "desktop), then act on what is actually there."
                    ),
                })
                continue

        # Claiming success needs evidence. If nothing that ran actually
        # worked, say so instead of accepting the model's word for it.
        if desktop_used and pending_step():
            return desktop_blocked("I could not verify the next desktop step.", step)
        if performed and not any(verified):
            said_is_failure = True
            said = ("I could not verify that the action succeeded. "
                    f"The last action I tried was `{performed[-1][0]}`.")
        elif not said.strip():
            # The fallback error - the model gave no usable answer - is not
            # finished work either.
            said_is_failure = True
            said = ("I tried to run an action but the request came out "
                    "garbled, so nothing happened."
                    if (said_is_failure or unrunnable) else
                    "I ran out of ideas for that one. "
                    "Tell me a bit more about what you want and I will try again.")

        if return_details:
            ran = bool(performed) and any(verified)
            unresolved_prose = bool(
                tools is not False
                and re.search(
                    r"\b(?:is\s+not\s+found|was\s+not\s+found|not\s+found\s+in|could\s+not\s+find|"
                    r"unable\s+to\s+find|no\s+such\s+file|please\s+create)\b"
                    r"|\b(?:I(?:'ll|\s+will)|let\s+me)\s+(?:use|call|run)\s+the\s+`?[a-z0-9_]+`?\s+function\b",
                    said,
                    re.I,
                )
            )
            failed = ((said_is_failure or unrunnable) and not ran) or unresolved_prose
            return {
                "outcome": "failed" if failed else "completed",
                "output": said,
                "tools": [p[0] for p in performed],
                "steps": step + 1,
                **({"verified_steps": list(confirmed)} if desktop_used else {}),
                "reason": (
                    "The model tried to run a tool that could not be "
                    "read or was not offered, so nothing happened."
                    if failed and unrunnable and not unresolved_prose
                    else (said if failed else "")
                ),
            }
        return said

    # The loop ran out of steps. Report what was said or wrap up state rather than nothing.
    if desktop_used and pending_step():
        return desktop_blocked("The desktop task exhausted its available steps.", max_steps - 1)
    last_tool = performed[-1][0] if performed else "none"
    login_required = False
    try:
        from assistant.browser.actions import _session
        s = _session()
        if s.started and s.looks_like_login():
            login_required = True
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)

    if login_required:
        out_msg = "I have opened the page, but signing in is required to continue. Please log in directly in the browser window."
    elif said:
        out_msg = said
    elif performed and any(verified):
        out_msg = f"Completed actions up to {last_tool}."
    elif performed:
        out_msg = (f"I could not complete that. The last action attempted was "
                   f"`{last_tool}`, and it did not work.")
    else:
        out_msg = "I could not work that one out."

    if return_details:
        return {
            "outcome": "out_of_steps",
            "output": out_msg,
            "tools": [p[0] for p in performed],
            "steps": max_steps,
            "reason": f"Exceeded maximum steps ({max_steps}) without finishing.",
        }
    return out_msg

# Openings that make an utterance a request for information rather than an
# instruction to act. A question deserves a spoken answer, so it must never be
# pushed back for "not doing anything".
_QUESTION_OPENERS = (
    "what", "who", "when", "where", "why", "how", "which", "whose",
    "is ", "are ", "was ", "were ", "do ", "does ", "did ", "can ", "could ",
    "should ", "would ", "will ", "am ", "have ", "has ", "tell me", "explain",
    "describe", "summarise", "summarize", "any ", "anything",
)


def _stopped_short(request, reply, tools_run):
    """True when an instruction came back unfinished instead of carried out.

    Two shapes count: nothing was done at all, or the reply hands the decision
    back to the user. Both leave the machine exactly as it was, which for an
    instruction is a failure however politely it is worded.
    """
    asked = str(request or "").strip().lower()
    if not asked or asked.endswith("?"):
        return False
    if asked.startswith(_QUESTION_OPENERS):
        return False

    answer = str(reply or "").strip()
    if any(w in answer.lower() for w in ("sign in", "sign-in", "log in", "login", "password", "authenticate")):
        return False
    if tools_run == 0:
        return True
    # A question mark means the model is waiting on the user, not reporting.
    return "?" in answer

