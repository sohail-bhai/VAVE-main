from assistant.identity import PRODUCT
import argparse
import sys

from assistant.controller import AssistantController
from assistant.smoke_test import run_smoke_tests
from assistant import events
from assistant import logging_setup

def _port_in_use(host: str, port: int) -> bool:
    """True when something already answers on host:port.

    The API server binds late, after the safety bootstrap, so a taken port used
    to surface as a traceback from inside uvicorn. One probe up front turns that
    into a sentence. A wildcard bind is probed on loopback: that is the address
    the user's phone and the dashboard actually use.
    """
    import socket

    probe_host = "127.0.0.1" if host in {"", "0.0.0.0", "::"} else host
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.5)
            return probe.connect_ex((probe_host, int(port))) == 0
    except OSError:
        return False


def build_parser():
    parser = argparse.ArgumentParser(
        description=f"{PRODUCT} Desktop Assistant"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--text",
        help="Run one text command without using the microphone."
    )
    mode.add_argument(
        "--once",
        action="store_true",
        help="Listen for one microphone command, execute it, then exit."
    )
    mode.add_argument(
        "--smoke-test",
        action="store_true",
        help="Run safe command-router smoke checks with side effects stubbed."
    )
    mode.add_argument(
        "--gui",
        action="store_true",
        help="Launch the CustomTkinter desktop dashboard."
    )
    mode.add_argument(
        "--server",
        action="store_true",
        help="Run the control plane API so a paired phone can send remote tasks."
    )
    mode.add_argument(
        "--doctor",
        action="store_true",
        help="Check configuration, AI, audio, storage, browser, and runtime health."
    )
    parser.add_argument(
        "--approvals",
        action="store_true",
        help="List the destructive steps a headless run could not get approved.",
    )
    parser.add_argument(
        "--approve",
        metavar="ID",
        help="Approve one waiting step and re-run the request behind it.",
    )
    parser.add_argument(
        "--always",
        action="store_true",
        help="With --approve: allow that tool for the next hour, not just once.",
    )
    parser.add_argument(
        "--repair",
        "--repair-safe",
        dest="repair_safe",
        action="store_true",
        help="With --doctor: apply safe repairs (create missing folders, "
             "clear expired state, drop settings this version never reads). "
             "The previous config.json is kept as config.json.bak.",
    )
    parser.add_argument(
        "--deny",
        metavar="ID",
        help="Discard one waiting approval.",
    )
    parser.add_argument(
        "--revoke-handoff",
        metavar="TOKEN_OR_URL",
        default=None,
        help="Kill a shared download link before it expires: pass the token "
             "or the whole link. The file it copied goes too.",
    )
    parser.add_argument(
        "--toast-action",
        metavar="URI",
        help="Answer a waiting approval from a notification button: a "
             "vave://approval/approve/<id>/<nonce> or "
             "vave://approval/deny/<id>/<nonce> link. Same effect as "
             "--approve/--deny, but the link answers only its own question.",
    )
    parser.add_argument(
        "--no-speech",
        action="store_true",
        help="Print responses without using pyttsx3 text-to-speech."
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Rehearse consequential actions without executing them.",
    )
    parser.add_argument(
        "--auto-approve-safe",
        dest="auto_approve_safe",
        action="store_true",
        help="With --text: answer a confirmation about a tool the guard "
             "classifies as safe. Only reachable when the safety policy asks "
             "about safe tools (allow_safe off, confirm_safe on); sensitive "
             "and destructive actions always wait in the approvals queue.",
    )
    parser.add_argument(
        "--json",
        dest="doctor_json",
        action="store_true",
        help="With --doctor: print the checkup as JSON."
    )
    parser.add_argument(
        "--diagnostics",
        action="store_true",
        help="Write a redacted support bundle (zip): versions, doctor "
             "checkup, redacted config, log tail and recent journal entries."
    )
    parser.add_argument(
        "--eval",
        action="store_true",
        help="Run the usefulness eval: ~20 real requests against the "
             "installed model, scored and recorded (no tool side effects)."
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="API bind address for --server. Use 0.0.0.0 for phone access."
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="API port for --server."
    )
    return parser


# `vave <word>` spellings for the installed console script. Every flag form
# keeps working; these are just shorter to say and to document.
_SUBCOMMANDS = {
    "gui": ["--gui"],
    "serve": ["--server"],
    "once": ["--once"],
    "smoke": ["--smoke-test"],
    "doctor": ["--doctor"],
    "approvals": ["--approvals"],
    "approve": ["--approve"],
    "deny": ["--deny"],
}


def _expand_subcommand(argv):
    """Translate a leading `vave <word>` into its flag form. Pure function."""
    args = list(sys.argv[1:] if argv is None else argv)
    if args and not args[0].startswith("-") and args[0] in _SUBCOMMANDS:
        return _SUBCOMMANDS[args[0]] + args[1:]
    return args


def _pair_args(rest):
    """Keep `--port N` for `vave pair`; anything else is not a pairing option."""
    out = []
    items = list(rest)
    i = 0
    while i < len(items):
        if items[i] == "--port" and i + 1 < len(items):
            out += ["--port", items[i + 1]]
            i += 2
        else:
            i += 1
    return out


def main(argv=None):
    expanded = _expand_subcommand(argv)

    # Every mode logs crashes with version and platform from here on; a
    # one-shot command that dies still leaves a traceback in logs/vave.log.
    from assistant.crash_report import install as install_crash_hooks
    install_crash_hooks()

    if expanded and expanded[0] == "pair":
        # `vave pair` is not an assistant mode; it asks a running server
        # for a pairing code. Route straight to the API entry point.
        from assistant.api.app import main as api_main
        return api_main(["--pair"] + _pair_args(expanded[1:]))

    args = build_parser().parse_args(expanded)

    # `--json` and `--repair-safe` only mean something with --doctor. Silently
    # ignoring them would start the continuous voice loop, which is a
    # surprising thing to do to someone who asked for machine-readable output.
    if (args.doctor_json or args.repair_safe) and not args.doctor:
        build_parser().error("--json and --repair-safe require --doctor")

    # A notification button answers a stored approval by opening a vave://
    # link. It is the same action as --approve or --deny, so it is translated
    # into one here and everything below stays a single path. A link answers
    # as the link: the entry's nonce must match, and the ledger records that
    # the answer came from a notification rather than this terminal.
    args.answer_via = "cli"
    args.answer_nonce = ""
    if args.toast_action:
        from assistant import uri_actions
        parsed = uri_actions.parse_uri(args.toast_action)
        if parsed is None:
            print(f"That is not a {PRODUCT} action link.")
            return 1
        kind, approval_id, link_nonce = parsed
        if kind == "approve":
            args.approve = approval_id
        else:
            args.deny = approval_id
        args.answer_via = "toast"
        args.answer_nonce = link_nonce

    if args.doctor:
        from assistant.reliability.diagnostics import doctor_cli

        return doctor_cli(
            json_output=args.doctor_json,
            repair_safe=args.repair_safe,
        )

    if args.smoke_test:
        # Configure logging first; the smoke test reports results through logging.
        logging_setup.configure_logging()
        passed = run_smoke_tests()
        return 0 if passed else 1

    if args.diagnostics:
        logging_setup.configure_logging()
        from assistant import diagnostics
        return diagnostics.main()

    if args.eval:
        logging_setup.configure_logging()
        from assistant import usefulness_eval
        return usefulness_eval.main()

    if args.revoke_handoff is not None:
        # A link shared to the wrong chat dies here: the token is spent
        # without a download and the copied file goes with it.
        from assistant import file_handoff
        token = file_handoff.token_from(args.revoke_handoff)
        if not token:
            print("That does not look like a handoff token or link.")
            return 1
        if file_handoff.purge_token(token):
            print("The link is dead and the copied file is gone.")
            return 0
        print("No handoff was waiting with that token.")
        return 1

    long_lived = bool(
        args.gui or args.server
        or not (args.text is not None or args.once or args.approvals
                or args.approve is not None or args.deny is not None)
    )
    role = "gui" if args.gui else "server" if args.server else "voice"
    instance_lock = None
    if long_lived:
        from assistant.reliability.instance import InstanceLock

        instance_lock = InstanceLock(role)
        if not instance_lock.acquire():
            print(
                f"{PRODUCT} {role} is already running"
                + (
                    f" under PID {instance_lock.owner_pid}."
                    if instance_lock.owner_pid
                    else "."
                )
            )
            return 2

    from assistant import call_context
    previous_dry_run = call_context.set_process_dry_run(args.dry_run)
    if args.dry_run:
        print("DRY RUN: consequential actions will be simulated.")

    try:
        from assistant.bootstrap import bootstrap_safety
        bus = bootstrap_safety(start_runtime_services=long_lived)

        if args.gui:
            from vave_gui import main as gui_main
            # The dashboard is a mode like any other: --no-speech means the
            # same thing there as it does on the console.
            return gui_main(acquire_lock=False,
                            speech_enabled=not args.no_speech)

        if args.server:
            if _port_in_use(args.host, args.port):
                print(
                    f"{PRODUCT} server cannot start: {args.host}:{args.port} is "
                    f"already in use (another {PRODUCT}, or another program)."
                )
                print("Stop it, or pick a free port: --port 8766")
                return 2
            try:
                from assistant.api.app import main as api_main
            except ModuleNotFoundError as error:
                if error.name in {"fastapi", "uvicorn", "python_multipart"}:
                    print(
                        f"{PRODUCT} API dependencies are missing in this Python environment.\n"
                        "Use the project venv or install requirements:\n\n"
                        "    source venv/bin/activate\n"
                        "    python main.py --server --host 0.0.0.0 --port 8765\n\n"
                        "or:\n\n"
                        "    python -m pip install -r requirements.txt"
                    )
                    return 1
                raise
            return api_main(["--host", args.host, "--port", str(args.port)])

        controller = AssistantController(
            event_bus=bus,
            speech_enabled=not args.no_speech,
            start_background_services=long_lived,
        )

        from assistant import approvals as approval_store

        if args.approvals:
            print(approval_store.format_pending())
            return 0

        if args.deny is not None:
            denied = approval_store.deny(
                args.deny, via=args.answer_via, nonce=args.answer_nonce)
            if not denied:
                print(f"No approval is waiting with id {args.deny}."
                      if args.answer_via != "toast" else
                      "That link does not answer this question: it is wrong, "
                      "or it was already used.")
                return 1
            print(f"Denied {denied['id']}: {denied['action'][:120]}")
            return 0

        if args.approve is not None:
            approved = approval_store.approve(
                args.approve, "tool" if args.always else "once",
                via=args.answer_via, nonce=args.answer_nonce)
            if not approved:
                print(f"No approval is waiting with id {args.approve}."
                      if args.answer_via != "toast" else
                      "That link does not answer this question: it is wrong, "
                      "or it was already used.")
                return 1
            print(f"Approved {approved['id']}: {approved['action'][:120]}")
            stored = approved.get("instruction", "")
            if not stored:
                print("That approval has no stored request, so nothing was re-run.")
                return 0
            # The rerun has no microphone either; the grant is what lets the
            # same action through, once.
            from assistant import confirm as confirmation
            confirmation.set_interactive(False)
            confirmation.set_instruction(stored)
            print(f"Re-running: {stored}")
            controller.handle_text_command(stored)
            if approval_store.entries():
                print(approval_store.format_pending())
            return 0

        if args.text is not None:
            # One-shot text mode has no listener, so a spoken "proceed?" can never
            # be answered. Say that up front instead of looping on the microphone.
            from assistant import confirm
            confirm.set_interactive(False)
            if args.auto_approve_safe:
                confirm.set_auto_approve_safe(True)
            confirm.set_instruction(args.text)
            print(f"Running text command once: {args.text}")
            controller.handle_text_command(args.text)
            waiting = approval_store.entries()
            if waiting:
                print(approval_store.format_pending())
            return 0

        if args.once:
            print("One-listen mode: listening for one command.")
            controller.run_once()
            return 0

        # The continuous voice loop is what a plain `vave` runs. Long-lived
        # modes pick up where a previous process stopped; one-shots above
        # return before this on purpose.
        from assistant.bootstrap import resume_interrupted_tasks, warm_start
        from assistant import brief_push, knowledge_refresh, routines

        warm_start()
        resume_interrupted_tasks()
        knowledge_refresh.start(say=print)
        # Scheduled routines are unattended: dispatch them under the
        # routine origin (Phase 2E WP6), never the awake-user voice one.
        routines.start(lambda command: controller.handle_text_command(
            command, origin="routine"))
        brief_push.start()
        controller.run_forever()
        return 0
    finally:
        if long_lived:
            try:
                from assistant.bootstrap import shutdown_runtime

                shutdown_runtime()
            except Exception:
                pass
        else:
            # One-shot CLI runs may lazily open the control-plane or secrets
            # SQLite store (e.g. shortcut lookup). Close only already-imported
            # singletons so nothing leaks at exit without opening new DBs.
            for _mod_name, _reset_fn in (
                ("assistant.control.executor", "reset_executor"),
                ("assistant.control.service", "reset_control_plane"),
                ("assistant.control.secrets", "reset_shared_store"),
            ):
                _mod = sys.modules.get(_mod_name)
                if _mod is not None:
                    try:
                        getattr(_mod, _reset_fn)()
                    except Exception:
                        import logging
                        logging.getLogger(__name__).debug(
                            "One-shot cleanup skipped for %s.%s", _mod_name, _reset_fn, exc_info=True)
        if instance_lock is not None:
            instance_lock.release()
        call_context.set_process_dry_run(previous_dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
