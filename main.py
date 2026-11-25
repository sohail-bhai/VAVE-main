import argparse
import sys

from assistant.controller import AssistantController
from assistant.smoke_test import run_smoke_tests
from assistant import events
from assistant import logging_setup

def build_parser():
    parser = argparse.ArgumentParser(
        description="TEJAS Desktop Assistant"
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
        help="Check this machine read-only and report what needs fixing."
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
        "--notify",
        action="store_true",
        help="With --approvals: also send the waiting list to Telegram.",
    )
    parser.add_argument(
        "--repair",
        action="store_true",
        help="With --doctor: create missing folders and clear expired state.",
    )
    parser.add_argument(
        "--deny",
        metavar="ID",
        help="Discard one waiting approval.",
    )
    parser.add_argument(
        "--no-speech",
        action="store_true",
        help="Print responses without using pyttsx3 text-to-speech."
    )
    parser.add_argument(
        "--json",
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


# `tejas <word>` spellings for the installed console script. Every flag form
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
    """Translate a leading `tejas <word>` into its flag form. Pure function."""
    args = list(sys.argv[1:] if argv is None else argv)
    if args and not args[0].startswith("-") and args[0] in _SUBCOMMANDS:
        return _SUBCOMMANDS[args[0]] + args[1:]
    return args


def _pair_args(rest):
    """Keep `--port N` for `tejas pair`; anything else is not a pairing option."""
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
    # one-shot command that dies still leaves a traceback in logs/tejas.log.
    from assistant.crash_report import install as install_crash_hooks
    install_crash_hooks()

    if expanded and expanded[0] == "pair":
        # `tejas pair` is not an assistant mode; it asks a running server
        # for a pairing code. Route straight to the API entry point.
        from assistant.api.app import main as api_main
        return api_main(["--pair"] + _pair_args(expanded[1:]))

    args = build_parser().parse_args(expanded)

    # `--json` only means something with --doctor. Silently ignoring it would
    # start the continuous voice loop, which is a surprising thing to do to
    # someone who asked for machine-readable output.
    if args.json and not args.doctor:
        build_parser().error("--json only works with --doctor")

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

    if args.doctor:
        from assistant.doctor import main as doctor_main
        doctor_args = ["--json"] if args.json else []
        if args.repair:
            doctor_args.append("--repair")
        return doctor_main(doctor_args)

    from assistant.bootstrap import bootstrap_safety, warm_start
    bus = bootstrap_safety()
    # Long-lived modes only: a one-shot command exits before a warm-up thread
    # would ever be useful, and it should not pay for one.
    if not (getattr(args, "text", None) or getattr(args, "once", False)
            or args.approvals or args.approve or args.deny):
        warm_start()

    if args.gui:
        from tejas_gui import main as gui_main
        return gui_main(cli=True)

    if args.server:
        try:
            from assistant.api.app import main as api_main
        except ModuleNotFoundError as error:
            if error.name in {"fastapi", "uvicorn", "python_multipart"}:
                print(
                    "TEJAS API dependencies are missing in this Python environment.\n"
                    "Use the project venv or install requirements:\n\n"
                    "    source venv/bin/activate\n"
                    "    python main.py --server --host 0.0.0.0 --port 8765\n\n"
                    "or:\n\n"
                    "    python -m pip install -r requirements.txt"
                )
                return 1
            raise
        return api_main(["--host", args.host, "--port", str(args.port)])

    controller = AssistantController(event_bus=bus, speech_enabled=not args.no_speech)

    from assistant import approvals as approval_store

    if args.approvals:
        print(approval_store.format_pending())
        if args.notify:
            sent = approval_store.notify_pending()
            print("Sent to Telegram." if sent
                  else "Telegram is not configured, or nothing is waiting.")
        return 0

    if args.deny:
        denied = approval_store.deny(args.deny)
        if not denied:
            print(f"No approval is waiting with id {args.deny}.")
            return 1
        print(f"Denied {denied['id']}: {denied['action'][:120]}")
        return 0

    if args.approve:
        approved = approval_store.approve(
            args.approve, "tool" if args.always else "once")
        if not approved:
            print(f"No approval is waiting with id {args.approve}.")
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

    if args.text:
        # One-shot text mode has no listener, so a spoken "proceed?" can never
        # be answered. Say that up front instead of looping on the microphone.
        from assistant import confirm
        confirm.set_interactive(False)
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

    # Long-lived modes pick up where a previous process stopped. One-shots
    # above return before this on purpose.
    from assistant.bootstrap import resume_interrupted_tasks
    resume_interrupted_tasks()

    # Only long-lived modes keep opted-in knowledge folders fresh; this is a
    # no-op unless knowledge_auto_refresh_minutes and knowledge_folders are set.
    from assistant import knowledge_refresh
    knowledge_refresh.start(say=print)

    # Opt-in scheduled routines; empty scheduled_routines means nothing runs.
    from assistant import routines
    routines.start(controller.handle_text_command)

    controller.run_forever()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
