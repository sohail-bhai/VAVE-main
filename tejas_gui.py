import sys
import time as _time

# Cold-start baseline: taken before anything heavy imports, so the sample
# covers interpreter start -> dashboard ready.
_PROCESS_STARTED = _time.time()


def main(cli=False):
    """Launch the desktop dashboard.

    `cli=True` is passed by main.py's `--gui` branch: the arguments were
    already parsed there, so go straight to the window. Without it, an
    installed copy that is given any flag (e.g. `TEJAS.exe --doctor`) hands
    the arguments to main.py's parser instead of silently opening the GUI.
    """
    if not cli and sys.argv[1:]:
        from main import main as cli_main
        return cli_main()

    # The GUI path installs crash logging itself; main.py's parser does it
    # for every other mode, but a bare `tejas_gui` import reaches neither.
    from assistant.crash_report import install as install_crash_hooks
    install_crash_hooks()
    from assistant import instance_guard

    with instance_guard.startup_lease("gui") as lease:
        if not lease.acquired:
            print(f"TEJAS is already running its dashboard ({lease.holder}).")
            return 1
        try:
            from gui.app import TejasDashboardApp
        except ModuleNotFoundError as error:
            if error.name == "customtkinter":
                print("CustomTkinter is not installed.")
                print("Install dependencies with: pip install -r requirements.txt")
                return 1
            raise

        # Warm the Start-menu index in the background for real launches only.
        from assistant.bootstrap import warm_start
        warm_start()

        app = TejasDashboardApp()
        try:
            from assistant import latency
            latency.record_cold_start(_time.time() - _PROCESS_STARTED)
        except Exception:
            pass
        app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
