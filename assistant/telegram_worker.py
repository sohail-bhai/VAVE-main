"""The Telegram poll loop and everything one message may trigger.

Moved out of telegram_sync as-is: the whole long-poll worker - pairing, the
role gate, the inline keyboard, the command queue, the remote screen, the
files. Every name it reaches back into (the senders, the roles, the question
answer, the helpers, the settings and the pairing state) goes through the
telegram_sync namespace at call time, so tests patching
assistant.telegram_sync.<name> see exactly the calls they always did. The
pairing state it clears on success is telegram_sync's module state, written
through that same namespace. telegram_sync re-exports the worker as
_telegram_worker and starts it, unchanged.
"""
from __future__ import annotations

import logging
logger = logging.getLogger("assistant.telegram_sync")

import json

from assistant import guard
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

# telegram_sync re-exports these names at the bottom of its module, so the
# import must be lazy (deferred to first attribute access) to avoid a
# circular dependency at module load time. Calls into it go through this
# namespace at call time, so tests patching assistant.telegram_sync.<name>
# keep working.
class _LazyModule:
    def __init__(self, module_name):
        self._module_name = module_name
        self._mod = None
    def __getattr__(self, name):
        if self._mod is None:
            import importlib
            self._mod = importlib.import_module(self._module_name)
        return getattr(self._mod, name)


telegram_sync = _LazyModule("assistant.telegram_sync")

def _telegram_worker():
    # The pairing code is cleared on success; without this declaration that
    # assignment made it a local and every unpaired message raised
    # UnboundLocalError instead of comparing the code.
    telegram_sync.call_context.set_origin("telegram")

    from assistant.control.secrets import resolve_setting
    token = resolve_setting(telegram_sync.get_setting("telegram_bot_token", ""))
    chat_id = telegram_sync.get_setting("telegram_chat_id", "")

    if not token:
        logger.info("[VAVE] Telegram bot token not configured, or its secret "
                    "could not be resolved. Remote execution disabled.")
        telegram_sync._telegram_active = False
        telegram_sync._release_lock()
        return
        
    logger.info(f"[VAVE] Connecting to Telegram Bot from PID {os.getpid()}...")
    
    # Pre-emptively delete any existing webhooks that might cause a 409 Conflict with getUpdates
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{token}/deleteWebhook", timeout=5)
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)
        
    offset = 0
    conflict_streak = 0
    
    while telegram_sync._telegram_active:
        try:
            # Short bounded long-poll keeps shutdown deterministic while
            # still avoiding a busy API loop. The parameters travel in the
            # POST body, not the query string, so proxies and access logs
            # don't record this side of the token.
            url = f"https://api.telegram.org/bot{token}/getUpdates"
            params = urllib.parse.urlencode({"offset": offset, "timeout": 2}).encode('utf-8')
            req = urllib.request.Request(url, data=params)
            
            with urllib.request.urlopen(req, timeout=4) as response:
                result = json.loads(response.read().decode('utf-8'))
                
                if result.get("ok"):
                    conflict_streak = 0
                    for update in result.get("result", []):
                        offset = update["update_id"] + 1
                        
                        # 1. Handle Inline Keyboard button clicks
                        callback_query = update.get("callback_query")
                        if callback_query:
                            cb_id = callback_query.get("id")
                            cb_data = str(callback_query.get("data", "")).strip()
                            cb_chat_id = str(callback_query.get("message", {}).get("chat", {}).get("id", ""))
                            
                            if cb_chat_id == chat_id:
                                cb_lower = cb_data.lower()
                                if cb_lower.startswith("/yes ") or cb_lower.startswith("/no "):
                                    from assistant import confirm
                                    parts = cb_lower.split(" ")
                                    if len(parts) >= 2:
                                        approved = cb_lower.startswith("/yes")
                                        if not guard.dry_run_active():
                                            confirm.resolve(parts[1], approved)
                                        telegram_sync._answer_callback_query(token, cb_id, f"{'Approved' if approved else 'Denied'}")
                                        telegram_sync.send_telegram_message(
                                            token, chat_id,
                                            f"{'✅ Approved' if approved else '❌ Denied'} task request: {parts[1]}"
                                        )
                            continue

                        # 1b. Edits must never re-run a command: correcting a
                        # typo has to stay a cosmetic change. Silent on purpose -
                        # the phone must not chatter.
                        if update.get("edited_message"):
                            logger.info("[Telegram] Ignoring an edited message (never re-runs).")
                            continue

                        # 2. Handle standard messages
                        message = update.get("message", {})
                        text = message.get("text", "")
                        voice = message.get("voice")
                        sender_chat_id = str(message.get("chat", {}).get("id", ""))

                        # Security Check: Only allow commands from authorized chat ID
                        if not chat_id:
                            clean_t = str(text or "").strip()
                            if clean_t.lower().startswith("/pair ") or clean_t.lower().startswith("pair "):
                                code_entered = clean_t.split(" ", 1)[1].strip()
                                if telegram_sync._telegram_pairing_code and time.time() < telegram_sync._telegram_pairing_expiry and code_entered == telegram_sync._telegram_pairing_code:
                                    logger.info(f"[VAVE] Telegram successfully paired with Chat ID: {sender_chat_id}")
                                    telegram_sync.update_setting("telegram_chat_id", sender_chat_id)
                                    chat_id = sender_chat_id
                                    telegram_sync._telegram_pairing_code = None
                                    telegram_sync.send_telegram_message(token, chat_id, "✅ VAVE Remote Link Established. Paired successfully!")
                                    continue
                                else:
                                    telegram_sync.send_telegram_message(token, sender_chat_id, "❌ Invalid or expired pairing code. Ask your desktop assistant for a new code by saying 'pair telegram'.")
                                    continue
                            else:
                                telegram_sync.send_telegram_message(token, sender_chat_id, "🔒 This VAVE assistant is unpaired. To link your phone, say 'pair telegram' on your desktop and reply with: /pair <6-digit-code>")
                                continue

                        role = telegram_sync._role_for(sender_chat_id)
                        if not role:
                            if text or voice:
                                logger.info(f"[VAVE] Unauthorized access attempt from Chat ID: {sender_chat_id}")
                            continue

                        # Process photo if received
                        photo = message.get("photo")
                        if not text and photo:
                            if not telegram_sync._role_allows(role, "photo"):
                                telegram_sync.send_telegram_message(token, chat_id,
                                                      "That one isn't available to this chat.")
                                continue
                            file_id = photo[-1]["file_id"]
                            caption = (message.get("caption") or "").strip() or "Describe what you see in this photo in detail."
                            telegram_sync.send_telegram_message(token, chat_id, "🔍 Analyzing photo with local vision AI...")
                            analysis = telegram_sync._analyze_telegram_photo(token, file_id, caption)
                            telegram_sync.send_telegram_message(token, chat_id, f"🔍 Vision Analysis:\n{analysis}")
                            continue

                        # Documents land in data/inbox (size-capped) instead
                        # of leaving the person waiting for an answer.
                        if not text and message.get("document"):
                            if not telegram_sync._role_allows(role, "files"):
                                telegram_sync.send_telegram_message(token, chat_id,
                                                      "That one isn't available to this chat.")
                                continue
                            reply = telegram_sync._handle_incoming_document(token, chat_id,
                                                              message.get("document"))
                            telegram_sync.send_telegram_message(token, chat_id, f"📎 {reply}")
                            continue

                        # Transcribe voice note if received
                        if not text and voice:
                            file_id = voice.get("file_id")
                            if file_id:
                                telegram_sync.send_telegram_message(token, chat_id, "🎙️ Transcribing voice note...")
                                recognized = telegram_sync._transcribe_telegram_voice(token, file_id)
                                if recognized:
                                    telegram_sync.send_telegram_message(token, chat_id, f"🎙️ Recognized: \"{recognized}\"")
                                    text = recognized
                                else:
                                    telegram_sync.send_telegram_message(token, chat_id, "⚠️ Could not transcribe voice note.")
                                    continue

                        if text:
                            logger.info(f"\n[Telegram Message Received]: {text}")
                            text_clean = text.strip()
                            text_lower = text_clean.lower()

                            # One gate for every chat line: the role decides
                            # what this chat may do. A guest/family question is
                            # answered in words - no tools, no machine.
                            action = telegram_sync._command_action(text_lower)
                            if not telegram_sync._role_allows(role, action):
                                telegram_sync.send_telegram_message(token, chat_id,
                                                      "That one isn't available to this chat.")
                                continue
                            if action == "question" and role != "owner":
                                from assistant import chat_memory
                                chat_memory.remember(sender_chat_id, "user", text_clean)
                                answer = telegram_sync._question_answer(text_clean)
                                chat_memory.remember(sender_chat_id, "assistant", answer)
                                telegram_sync.send_telegram_message(token, chat_id, answer)
                                continue

                            # Fast-path: Direct desktop screenshot send to phone
                            if text_lower in ["screenshot", "send screenshot", "take screenshot", "/screenshot"]:
                                telegram_sync.send_telegram_message(token, chat_id, "📸 Capturing desktop screenshot...")
                                res = telegram_sync.send_telegram_screenshot()
                                if not res.startswith("Captured"):
                                    telegram_sync.send_telegram_message(token, chat_id, f"⚠️ {res}")
                                continue
                            
                            if text_lower in ["/start", "start"]:
                                telegram_sync.send_telegram_message(
                                    token,
                                    chat_id,
                                    "Greetings! VAVE Remote Link is active and connected to your desktop. How can I assist you, Sir?"
                                )
                                continue

                            if text_lower in ["/help", "help"]:
                                telegram_sync.send_telegram_message(
                                    token,
                                    chat_id,
                                    "🚀 VAVE Project Powerhouse Commands:\n"
                                    "- /project <goal> (Synthesizes VisionSpec, delegates to OpenCode/Swarm/OpenClaw & loops critique)\n"
                                    "- /status (System health & project progress)\n"
                                    "- /gaps (Review logged capability gaps for End-of-Day review)\n"
                                    "- /approve_gap <id> (Approve & trigger autonomous self-implementation)\n"
                                    "- /approve_all_gaps (Batch approve & implement all pending gaps)\n"
                                    "- /reject_gap <id> (Dismiss capability gap)\n\n"
                                    "Desktop & AI Controls:\n"
                                    "- Ask any question (uses local Ollama AI brain)\n"
                                    "- Send a photo (analyzed with local vision AI)\n"
                                    "- Send a voice note (transcribed and executed)\n"
                                    "- 'screenshot' or 'send screenshot' (receives desktop snapshot)\n"
                                    "- '/file <path>' (send a file from your shared folders)\n"
                                    "- Send a document (saved to data/inbox on the PC)\n"
                                    "- '/screen' + '/tap <x> <y>' + '/scroll up|down' + '/readscreen' (remote screen)\n"
                                    "- 'time' or 'date' (check system clock)\n"
                                    "- 'battery' (hardware battery status)\n"
                                    "- 'take a note <text>' (save persistent note)\n"
                                    "- 'read notes' (view notes)\n"
                                    "- Tap [Approve] / [Deny] buttons or '/yes <id>' / '/no <id>'\n"
                                    "- '/approvals' (steps waiting for you)\n"
                                    "- '/approve <id>' or '/deny <id>' (answer one; approve re-runs it)\n"
                                    "- '/digest' (see what was held back while the phone stayed quiet)\n"
                                    "- '/policy off|urgent|all' (automatic pushes; off by default)\n"
                                    "- '/quiet HH:MM-HH:MM' (hours when no push may arrive)\n"
                                    "- '/remind <when> <what>' (e.g. 'in 20 minutes tea', 'at 18:30 call mom every day')\n"
                                    "- '/remind list' / '/remind cancel <id>'\n"
                                    "- 'what did I ask earlier' (this chat's memory) / '/forget' (clear it)\n"
                                    "- '/whoami' (your role); '/allow <chat_id> family|guest', '/peers', '/remove <id>' (owner)\n"
                                    "- '/kill' (emergency kill switch)"
                                )
                                continue

                            if text_lower in ["/approvals", "approvals"]:
                                from assistant import approvals
                                waiting = approvals.entries()
                                if not waiting:
                                    telegram_sync.send_telegram_message(token, chat_id,
                                                          "No approvals are waiting.")
                                else:
                                    lines = ["Approvals waiting:"]
                                    for entry in waiting[:10]:
                                        lines.append(
                                            f"• {entry.get('id', '?')}  "
                                            f"{str(entry.get('action') or '')[:120]}")
                                    lines.append("Reply /approve <id> or /deny <id>")
                                    telegram_sync.send_telegram_message(token, chat_id,
                                                          "\n".join(lines))
                                continue

                            if (text_lower.startswith("/approve ")
                                    or text_lower.startswith("/deny ")):
                                from assistant import approvals
                                approving = text_lower.startswith("/approve")
                                wanted = text_clean.split(" ", 1)[1].strip()
                                entry = (approvals.approve(wanted, via="telegram")
                                         if approving
                                         else approvals.deny(wanted, via="telegram"))
                                if not entry:
                                    telegram_sync.send_telegram_message(
                                        token, chat_id,
                                        f"No approval is waiting with id {wanted}.")
                                    continue
                                if not approving:
                                    telegram_sync.send_telegram_message(token, chat_id,
                                                          f"Denied {wanted}.")
                                    continue
                                stored = str(entry.get("instruction") or "").strip()
                                telegram_sync.send_telegram_message(
                                    token, chat_id,
                                    f"Approved {wanted}. Re-running the original request.")
                                if stored:
                                    telegram_sync._enqueue_command(stored)
                            # Project Powerhouse: Autonomous Multi-Tool Management
                            if text_lower == "/project" or text_lower.startswith("/project "):
                                goal_text = text_clean[8:].strip()
                                if not goal_text:
                                    telegram_sync.send_telegram_message(token, chat_id, "Usage: /project <goal description>")
                                    continue

                                def _run_bg_project(g_text=goal_text):
                                    try:
                                        from assistant.project_manager import ProjectManager

                                        pm = ProjectManager()
                                        res = pm.run_managed_project(g_text)
                                        cycles = res.get("cycles_run", 0)
                                        if res.get("dry_run"):
                                            telegram_sync.send_telegram_message(
                                                token, chat_id, res.get("summary", "DRY RUN")
                                            )
                                        elif res.get("ok"):
                                            telegram_sync.send_telegram_message(
                                                token,
                                                chat_id,
                                                f"✅ Managed Project Completed in {cycles} cycle(s)!\n\n{res.get('summary')}",
                                            )
                                        else:
                                            telegram_sync.send_telegram_message(
                                                token,
                                                chat_id,
                                                f"⚠️ Managed Project stopped without approval ({cycles} cycles).\n\n{res.get('summary')}",
                                            )
                                    except Exception:
                                        logger.exception("Telegram project execution failed")
                                        telegram_sync.send_telegram_message(
                                            token,
                                            chat_id,
                                            "❌ Project execution failed. Check desktop logs for details.",
                                        )

                                if telegram_sync._start_autonomy_job(_run_bg_project, "telegram-project"):
                                    telegram_sync.send_telegram_message(
                                        token,
                                        chat_id,
                                        f"🚀 Managed Project Dispatched\nGoal: {goal_text}\n\nSynthesizing VisionSpec, orchestrating coding engines, and running critique loops...",
                                    )
                                else:
                                    telegram_sync.send_telegram_message(
                                        token,
                                        chat_id,
                                        "⚠️ Another managed project or evolution build is already running.",
                                    )
                                continue

                            # Self-Evolution & EOD Review Commands
                            if text_lower in ["/gaps", "gaps"]:
                                from assistant.self_evolution import generate_eod_summary
                                telegram_sync.send_telegram_message(token, chat_id, generate_eod_summary())
                                continue

                            if guard.dry_run_active() and (
                                text_lower.startswith(("/approve_gap ", "/reject_gap ", "/yes ", "/no "))
                                or text_lower in ("/approve_all_gaps", "approve all gaps")
                            ):
                                telegram_sync.send_telegram_message(
                                    token, chat_id, "DRY RUN: no approval or gap state changed."
                                )
                                continue

                            if text_lower.startswith("/approve_gap "):
                                gap_id_target = text_clean.split(" ", 1)[1].strip()
                                if telegram_sync._autonomy_lock.locked():
                                    telegram_sync.send_telegram_message(
                                        token,
                                        chat_id,
                                        "⚠️ Another managed project or evolution build is already running.",
                                    )
                                    continue
                                from assistant.self_evolution import (
                                    approve_gap,
                                    get_capability_gap,
                                    implement_capability,
                                )
                                gap = get_capability_gap(gap_id_target)
                                app_res = (
                                    {"ok": True}
                                    if gap and gap.status == "approved"
                                    else approve_gap(gap_id_target)
                                )
                                if not app_res.get("ok"):
                                    telegram_sync.send_telegram_message(token, chat_id, f"❌ {app_res.get('error')}")
                                else:
                                    telegram_sync.send_telegram_message(
                                        token,
                                        chat_id,
                                        f"⚙️ *Autonomous Evolution Started*\nBuilding & verifying capability for `{gap_id_target}`..."
                                    )
                                    def _run_bg_impl(gid=gap_id_target):
                                        try:
                                            impl_res = implement_capability(gid)
                                            if impl_res.get("ok"):
                                                telegram_sync.send_telegram_message(
                                                    token,
                                                    chat_id,
                                                    f"🎉 Self-Evolution Succeeded for {gid}!\n{impl_res.get('message')}"
                                                )
                                            else:
                                                telegram_sync.send_telegram_message(
                                                    token,
                                                    chat_id,
                                                    f"❌ Self-Evolution Failed for {gid}:\n{impl_res.get('message')}"
                                                )
                                        except Exception:
                                            logger.exception("Self-evolution execution failed")
                                            telegram_sync.send_telegram_message(
                                                token,
                                                chat_id,
                                                "❌ Evolution build failed. Check desktop logs for details.",
                                            )
                                    if not telegram_sync._start_autonomy_job(_run_bg_impl, "telegram-evolution"):
                                        telegram_sync.send_telegram_message(
                                            token,
                                            chat_id,
                                            "⚠️ Another managed project or evolution build is already running. Gap remains approved.",
                                        )
                                continue

                            if text_lower in ["/approve_all_gaps", "approve all gaps"]:
                                if telegram_sync._autonomy_lock.locked():
                                    telegram_sync.send_telegram_message(
                                        token,
                                        chat_id,
                                        "⚠️ Another managed project or evolution build is already running.",
                                    )
                                    continue
                                from assistant.self_evolution import list_capability_gaps, approve_gap, implement_all_approved_gaps
                                pending_gaps = list_capability_gaps(status="pending")
                                if not pending_gaps:
                                    telegram_sync.send_telegram_message(token, chat_id, "No pending capability gaps to approve.")
                                else:
                                    for g in pending_gaps:
                                        approve_gap(g.id)
                                    telegram_sync.send_telegram_message(
                                        token,
                                        chat_id,
                                        f"⚙️ Approved {len(pending_gaps)} gap(s). Beginning batch autonomous implementation..."
                                    )
                                    def _run_bg_all_impl():
                                        try:
                                            res = implement_all_approved_gaps()
                                            telegram_sync.send_telegram_message(
                                                token,
                                                chat_id,
                                                f"Batch evolution completed: {res.get('successful')}/{res.get('total')} succeeded."
                                            )
                                        except Exception:
                                            logger.exception("Batch evolution execution failed")
                                            telegram_sync.send_telegram_message(
                                                token,
                                                chat_id,
                                                "❌ Batch evolution failed. Check desktop logs for details.",
                                            )
                                    if not telegram_sync._start_autonomy_job(
                                        _run_bg_all_impl,
                                        "telegram-evolution-batch",
                                    ):
                                        telegram_sync.send_telegram_message(
                                            token,
                                            chat_id,
                                            "⚠️ Another managed project or evolution build is already running. Gaps remain approved.",
                                        )
                                continue

                            if text_lower.startswith("/reject_gap "):
                                gap_id_target = text_clean.split(" ", 1)[1].strip()
                                from assistant.self_evolution import reject_gap
                                res = reject_gap(gap_id_target)
                                telegram_sync.send_telegram_message(
                                    token,
                                    chat_id,
                                    res.get("message") or f"❌ {res.get('error', 'Could not reject gap.')}",
                                )
                                continue

                            if text_lower in ("/approve_gap", "/reject_gap"):
                                telegram_sync.send_telegram_message(
                                    token,
                                    chat_id,
                                    f"Usage: {text_lower} <gap id>",
                                )
                                continue

                            if text_lower in ["/status", "status"]:
                                telegram_sync.send_telegram_message(token, chat_id, telegram_sync._telegram_status_text())
                                continue

                            if text_lower.startswith("/yes ") or text_lower.startswith("/no "):
                                from assistant import confirm
                                parts = text_lower.split(" ")
                                if len(parts) >= 2:
                                    approved = text_lower.startswith("/yes")
                                    confirm.resolve(parts[1], approved)
                                    telegram_sync.send_telegram_message(token, chat_id, f"Confirmation received ({parts[1]}).")
                                continue
                            if text_lower == "/kill":
                                from assistant.safety_stop import hard_stop
                                hard_stop(source="telegram")
                                telegram_sync.send_telegram_message(token, chat_id, "🚨 Kill switch activated. All tasks halted and overwatch stopped.")
                                continue

                            if text_lower == "/digest":
                                from assistant import notify_policy
                                entries = notify_policy.digest_take()
                                if not entries:
                                    telegram_sync.send_telegram_message(token, chat_id,
                                                          "Nothing held back. The phone stays quiet unless you ask.")
                                else:
                                    lines = [f"Held back while the phone stayed quiet ({len(entries)}):"]
                                    for entry in entries:
                                        lines.append(f"• [{entry.get('urgency', 'info')}] "
                                                     f"{entry.get('text', '')} ({entry.get('ts', '')})")
                                    telegram_sync.send_telegram_message(token, chat_id, "\n".join(lines))
                                continue

                            if text_lower == "/policy" or text_lower.startswith("/policy "):
                                from assistant import notify_policy
                                parts = text_lower.split(" ", 1)
                                if len(parts) == 1:
                                    telegram_sync.send_telegram_message(
                                        token, chat_id,
                                        f"Push policy: {notify_policy.current_policy()}\n"
                                        f"Quiet hours: {telegram_sync.get_setting('notify_quiet_hours', '') or 'none'}\n"
                                        "off = no automatic messages (default). "
                                        "urgent = approvals and security only. all = everything.\n"
                                        "Change with '/policy off|urgent|all' or '/quiet HH:MM-HH:MM'.")
                                    continue
                                wanted = parts[1].strip()
                                if wanted not in notify_policy.POLICIES:
                                    telegram_sync.send_telegram_message(token, chat_id,
                                                          "Use: /policy off|urgent|all")
                                    continue
                                telegram_sync.update_setting("notify_telegram_policy", wanted)
                                if wanted == "off":
                                    telegram_sync.send_telegram_message(
                                        token, chat_id,
                                        "Push policy set to off. The phone stays quiet; "
                                        "use /digest to pull anything held back.")
                                else:
                                    # Opting in also flips the master switch, or
                                    # the policy alone would change nothing.
                                    telegram_sync.update_setting("notify_telegram", True)
                                    telegram_sync.send_telegram_message(
                                        token, chat_id,
                                        f"Push policy set to {wanted}. Automatic messages "
                                        f"are now on. Use /policy off to silence the phone.")
                                continue

                            if text_lower.startswith("/quiet "):
                                from assistant import notify_policy
                                spec = text_clean.split(" ", 1)[1].strip()
                                if spec.lower() in ("none", "off"):
                                    telegram_sync.update_setting("notify_quiet_hours", "")
                                    telegram_sync.send_telegram_message(token, chat_id, "Quiet hours removed.")
                                    continue
                                if notify_policy.quiet_window(spec) is None:
                                    telegram_sync.send_telegram_message(token, chat_id,
                                                          "Use: /quiet HH:MM-HH:MM (e.g. 08:30-17:00), or /quiet none.")
                                    continue
                                telegram_sync.update_setting("notify_quiet_hours", spec)
                                telegram_sync.send_telegram_message(token, chat_id, f"Quiet hours set to {spec}.")
                                continue

                            if (text_lower == "/remind" or text_lower.startswith("/remind ")
                                    or text_lower.startswith("remind me")):
                                from assistant import reminders
                                body = text_clean.split(" ", 1)[1].strip() \
                                    if text_lower.startswith("/remind ") else \
                                    re.sub(r"^remind me (to |that )?", "", text_clean,
                                           flags=re.IGNORECASE).strip()
                                if text_lower == "/remind":
                                    telegram_sync.send_telegram_message(
                                        token, chat_id,
                                        "Use: /remind <when> <what> - e.g. '/remind in 20 minutes tea' "
                                        "or '/remind at 18:30 call mom every day'. "
                                        "'/remind list' shows what is pending, '/remind cancel <id>' removes one.")
                                    continue
                                if body.lower() in ("list", "show"):
                                    body = ""
                                    waiting = reminders.pending(chat_id)
                                    if not waiting:
                                        telegram_sync.send_telegram_message(token, chat_id, "No reminders are pending.")
                                    else:
                                        lines = ["Pending reminders:"]
                                        for entry in waiting[:15]:
                                            when = time.strftime(
                                                "%a %H:%M", time.localtime(entry["fire_at"]))
                                            daily = " (every day)" if entry.get("repeat") == "daily" else ""
                                            lines.append(f"• {entry['id']}  {when}{daily}  {entry['text']}")
                                        lines.append("Cancel with: /remind cancel <id>")
                                        telegram_sync.send_telegram_message(token, chat_id, "\n".join(lines))
                                    continue
                                if body.lower().startswith("cancel "):
                                    wanted = body.split(" ", 1)[1].strip()
                                    gone = reminders.cancel(wanted, chat_id)
                                    telegram_sync.send_telegram_message(
                                        token, chat_id,
                                        f"Cancelled {wanted}." if gone else
                                        f"No reminder with id {wanted}.")
                                    continue
                                when, what = reminders.parse_when(body)
                                if when is None or not what:
                                    telegram_sync.send_telegram_message(
                                        token, chat_id,
                                        "Tell me when and what, like: /remind in 20 minutes tea")
                                    continue
                                entry = reminders.add(chat_id, what, when)
                                stamp = time.strftime("%a %H:%M",
                                                      time.localtime(entry["fire_at"]))
                                daily = " every day" if entry.get("repeat") == "daily" else ""
                                telegram_sync.send_telegram_message(
                                    token, chat_id,
                                    f"⏰ Reminder set for {stamp}{daily}: {what}")
                                continue
                                
                            if text_lower.startswith("/file "):
                                wanted = text_clean.split(" ", 1)[1].strip()
                                telegram_sync.send_telegram_message(token, chat_id, "📎 Looking for that file...")
                                telegram_sync.send_telegram_message(token, chat_id,
                                                      telegram_sync._send_file_to_chat(token, chat_id, wanted))
                                continue

                            if text_lower == "/screen":
                                result = telegram_sync._remote_screen(token, sender_chat_id)
                                if result:
                                    telegram_sync.send_telegram_message(token, chat_id, result)
                                continue

                            if text_lower == "/readscreen":
                                telegram_sync.send_telegram_message(token, chat_id, telegram_sync._remote_read_screen())
                                continue

                            if text_lower in ("/scroll up", "/scroll down"):
                                telegram_sync.send_telegram_message(
                                    token, chat_id,
                                    telegram_sync._remote_scroll(text_lower.split(" ")[1]))
                                continue

                            tap_match = re.match(r"^/tap\s+(\d+)\s+(\d+)$", text_lower)
                            if tap_match:
                                telegram_sync.send_telegram_message(
                                    token, chat_id,
                                    telegram_sync._remote_tap(sender_chat_id,
                                                int(tap_match.group(1)),
                                                int(tap_match.group(2))))
                                continue

                            if text_lower == "/forget":
                                from assistant import chat_memory
                                dropped = chat_memory.forget(sender_chat_id)
                                telegram_sync.send_telegram_message(
                                    token, chat_id,
                                    f"Forgot this chat's history ({dropped} lines)."
                                    if dropped else "This chat has no history yet.")
                                continue

                            if text_lower == "/whoami":
                                telegram_sync.send_telegram_message(
                                    token, chat_id,
                                    f"This chat is: {role} (id {sender_chat_id})")
                                continue

                            if text_lower == "/peers":
                                peers = telegram_sync.get_setting("telegram_peers", []) or []
                                lines = [f"owner: {chat_id}"] + [
                                    f"{p.get('role', '?')}: {p.get('chat_id', '?')}"
                                    for p in peers]
                                telegram_sync.send_telegram_message(token, chat_id, "\n".join(lines))
                                continue

                            if text_lower.startswith("/allow "):
                                parts = text_clean.split()
                                if len(parts) != 3 or parts[2] not in ("family", "guest"):
                                    telegram_sync.send_telegram_message(
                                        token, chat_id,
                                        "Use: /allow <chat_id> family|guest")
                                    continue
                                peers = [p for p in (telegram_sync.get_setting("telegram_peers", []) or [])
                                         if str(p.get("chat_id")) != parts[1]]
                                peers.append({"chat_id": parts[1], "role": parts[2]})
                                telegram_sync.update_setting("telegram_peers", peers)
                                telegram_sync.send_telegram_message(
                                    token, chat_id,
                                    f"Allowed {parts[1]} as {parts[2]}.")
                                continue

                            if text_lower.startswith("/remove "):
                                wanted = text_clean.split(" ", 1)[1].strip()
                                peers = [p for p in (telegram_sync.get_setting("telegram_peers", []) or [])
                                         if str(p.get("chat_id")) != wanted]
                                telegram_sync.update_setting("telegram_peers", peers)
                                telegram_sync.send_telegram_message(token, chat_id, f"Removed {wanted}.")
                                continue

                            from assistant import chat_memory
                            chat_memory.remember(sender_chat_id, "user", text_clean)

                            # "What did I ask earlier" is answered from this
                            # chat's own log - no model, no tools.
                            recalled = chat_memory.recall(sender_chat_id, text_clean)
                            if recalled:
                                chat_memory.remember(sender_chat_id, "assistant", recalled)
                                telegram_sync.send_telegram_message(token, chat_id, recalled)
                                continue

                            telegram_sync.speak(f"Incoming remote command: {text_clean}")
                            queued = telegram_sync._enqueue_command(text_clean, sender_chat_id)
                            if queued is None:
                                telegram_sync.send_telegram_message(
                                    token, chat_id,
                                    "I'm still working through earlier commands. "
                                    "Try again in a bit.")
                            elif queued > 1:
                                telegram_sync.send_telegram_message(
                                    token, chat_id,
                                    f"Queued. {queued - 1} command(s) "
                                    "ahead of it.")
                                
        except urllib.error.HTTPError as e:
            if e.code == 409:
                conflict_streak += 1
                delay = _next_conflict_delay(conflict_streak)
                if conflict_streak == 1 or conflict_streak % 10 == 0:
                    logger.info(
                        "[Telegram Error 409 Conflict]: Another VAVE process is already "
                        "polling this bot (streak=%s). Backing off for %.0fs.",
                        conflict_streak,
                        delay,
                    )
                _sleep_interruptible(delay)
                continue
            elif e.code in (401, 404):
                # A rejected token never becomes valid by retrying, and the old
                # 5-second retry here is exactly what filled the log with 404s.
                # Stop the bridge and say why, once.
                logger.error("[Telegram] Bot token rejected (HTTP %s). Stopping "
                             "the Telegram bridge - check telegram_bot_token.",
                             e.code)
                break
            else:
                logger.info(f"[Telegram Network Error]: {e}")
                time.sleep(5)
        except urllib.error.URLError as e:
            # Network issue, wait and retry
            logger.info(f"[Telegram Network Error]: {e}")
            time.sleep(5)
        except Exception as e:
            logger.info(f"[Telegram Sync Error]: {e}")
            time.sleep(5)
            
        time.sleep(1)
    
    # Release the lock when the poller stops
    telegram_sync._release_lock()


def _next_conflict_delay(consecutive_conflicts: int, base: float = 30.0, cap: float = 300.0) -> float:
    """Compute bounded exponential backoff (30s..300s) for repeated HTTP 409 conflicts."""
    count = max(1, int(consecutive_conflicts))
    return float(min(cap, base * (2 ** (count - 1))))


def _sleep_interruptible(seconds: float) -> None:
    """Sleep in 1s chunks so stop_telegram_sync() exits cleanly without waiting the full backoff."""
    from assistant import telegram_sync

    deadline = time.monotonic() + max(0.0, float(seconds))
    while telegram_sync._telegram_active and time.monotonic() < deadline:
        time.sleep(min(1.0, max(0.05, deadline - time.monotonic())))
