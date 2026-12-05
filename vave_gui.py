"""VAVE desktop dashboard entry point."""
import sys
import time as _time

# Cold-start baseline: taken before anything heavy imports, so the sample
# covers interpreter start -> dashboard ready.
_PROCESS_STARTED = _time.time()


def main(cli=False, acquire_lock=True, speech_enabled=True):
    """Launch the desktop dashboard.

    `cli=True` is passed by main.py's `--gui` branch: the arguments were
    already parsed there, so go straight to the window. Without it, an
    installed copy that is given any flag (e.g. `VAVE.exe --doctor`) hands
    the arguments to main.py's parser instead of silently opening the GUI.
    `acquire_lock=False` when the caller already holds the runtime
    instance lock (main.py does for long-lived modes). `speech_enabled`
    carries `--no-speech` into the dashboard, which used to drop it.
    """
    if not cli and sys.argv[1:]:
        # Route only arguments that are actually meant for the CLI: flags or
        # a spelled subcommand (`vave pair`). Anything else (test runners,
        # file names) is not ours to parse.
        first = sys.argv[1]
        if first.startswith("-") or first == "pair":
            from main import main as cli_main
            return cli_main()

    # The GUI path installs crash logging itself; main.py's parser does it
    # for every other mode, but a bare `vave_gui` import reaches neither.
    from assistant.crash_report import install as install_crash_hooks
    install_crash_hooks()

    instance_lock = None
    if acquire_lock:
        from assistant.reliability.instance import InstanceLock

        instance_lock = InstanceLock("gui")
        if not instance_lock.acquire():
            owner = (
                f" under PID {instance_lock.owner_pid}"
                if instance_lock.owner_pid
                else ""
            )
            print(f"VAVE gui is already running{owner}.")
            return 2
    try:
        from assistant import instance_guard

        with instance_guard.startup_lease("gui") as lease:
            if not lease.acquired:
                print(f"VAVE is already running its dashboard ({lease.holder}).")
                return 1

            try:
                from gui.app import VaveDashboardApp
            except ModuleNotFoundError as error:
                if error.name == "customtkinter":
                    print("CustomTkinter is not installed.")
                    print("Install dependencies with: pip install -r requirements.txt")
                    return 1
                raise

            # Warm the Start-menu index in the background for real launches only.
            from assistant.bootstrap import warm_start
            warm_start()

            app = VaveDashboardApp(speech_enabled=speech_enabled)
            try:
                from assistant import latency
                latency.record_cold_start(_time.time() - _PROCESS_STARTED)
            except Exception:
                pass
            app.mainloop()
        return 0
    finally:
        if instance_lock is not None:
            instance_lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
