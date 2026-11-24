def main():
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
