import sys


def main(cli=False):
    """Launch the desktop dashboard.

    `cli=True` is passed by main.py's `--gui` branch: the arguments were
    already parsed there, so go straight to the window. Without it, an
    installed copy that is given any flag (e.g. `VAVE.exe --doctor`) hands
    the arguments to main.py's parser instead of silently opening the GUI.
    """
    if not cli and sys.argv[1:]:
        from main import main as cli_main
        return cli_main()

    # The GUI path installs crash logging itself; main.py's parser does it
    # for every other mode, but a bare `vave_gui` import reaches neither.
    from assistant.crash_report import install as install_crash_hooks
    install_crash_hooks()

    try:
        from gui.app import VaveDashboardApp
    except ModuleNotFoundError as error:
        if error.name == "customtkinter":
            print("CustomTkinter is not installed.")
            print("Install dependencies with: pip install -r requirements.txt")
            return 1
        raise

    # Warm the Start-menu index in the background. Done here rather than in the
    # window constructor, which tests also build.
    try:
        from assistant.bootstrap import warm_start
        warm_start()
    except Exception:
        pass

    app = VaveDashboardApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
