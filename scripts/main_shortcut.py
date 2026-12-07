"""Windows desktop shortcut that launches the committed local main build."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile


def _git(executable, repository, *arguments):
    return subprocess.run(
        [str(executable), "-C", str(repository), *arguments],
        capture_output=True, text=True, check=True, timeout=90,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout.strip()


def prepare_build(repository, builds, git):
    """Resolve main once and publish only a fully extracted checkout."""
    revision = _git(git, repository, "rev-parse", "--verify", "refs/heads/main^{commit}")
    builds.mkdir(parents=True, exist_ok=True)
    checkout = builds / revision
    entry = checkout / "vave_gui.py"
    if entry.is_file():
        return revision, entry

    with tempfile.TemporaryDirectory(dir=builds, prefix=".prepare-") as directory:
        archive = Path(directory) / "main.zip"
        staged = Path(directory) / "build"
        _git(git, repository, "archive", "--format=zip", f"--output={archive}", revision)
        with zipfile.ZipFile(archive) as snapshot:
            snapshot.extractall(staged)
        if not (staged / entry.name).is_file():
            raise ValueError("The local main branch has no VAVE dashboard entry point.")
        try:
            staged.rename(checkout)
        except OSError:
            # Another launch can publish the same commit while we unpack it.
            if not entry.is_file():
                raise
    return revision, entry


def install_shortcut(repository, launch_dir, git):
    from win32com.client import Dispatch

    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.is_file():
        raise FileNotFoundError("Use the Windows VAVE virtual environment to install the shortcut.")

    shell = Dispatch("WScript.Shell")
    desktop = Path(shell.SpecialFolders("Desktop"))
    shortcut_path = desktop / "VAVE.lnk"
    backup = launch_dir / "VAVE-original.lnk"
    launcher = launch_dir / "main_shortcut.py"
    if Path(__file__).resolve() != launcher.resolve():
        with tempfile.TemporaryDirectory(dir=launch_dir) as staging:
            prepared_launcher = Path(staging) / launcher.name
            shutil.copyfile(__file__, prepared_launcher)
            prepared_launcher.replace(launcher)

    if shortcut_path.exists() and not backup.exists():
        shutil.copy2(shortcut_path, backup)

    shortcut = shell.CreateShortcut(str(shortcut_path))
    shortcut.TargetPath = str(pythonw)
    shortcut.Arguments = subprocess.list2cmdline(
        [str(launcher), str(repository), "--git", str(git)])
    shortcut.WorkingDirectory = str(launch_dir)
    shortcut.Description = "VAVE desktop assistant from the current local main branch"
    shortcut.Save()
    return shortcut_path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path, help="VAVE checkout with your existing settings and data")
    parser.add_argument("--git", type=Path, help="absolute path to Git")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--install", action="store_true", help="set up the VAVE desktop shortcut")
    mode.add_argument("--check", action="store_true", help="prepare the current build without starting VAVE")
    args = parser.parse_args(argv)

    try:
        repository = args.repository.resolve(strict=True)
        git = args.git or shutil.which("git")
        if not git:
            raise FileNotFoundError("Git for Windows could not be found.")
        git = Path(git).resolve(strict=True)
        launch_dir = Path(os.environ["LOCALAPPDATA"]) / "VAVE-Launcher"
        revision, entry = prepare_build(repository, launch_dir / "builds", git)
        if args.install:
            print(f"Updated {install_shortcut(repository, launch_dir, git)}")
        if args.check or args.install:
            print(f"Local main {revision}\nDashboard {entry}\nSettings and data {repository}")
            return 0

        environment = dict(os.environ, VAVE_STATE_ROOT=str(repository))
        result = subprocess.run([sys.executable, str(entry)], cwd=repository, env=environment)
        if result.returncode in (1, 2):
            raise RuntimeError("VAVE could not open another dashboard. If it is running, quit from its tray menu and try again.")
        if result.returncode:
            raise RuntimeError("VAVE closed during startup. Check the logs folder in your VAVE checkout.")
        return 0
    except (KeyError, OSError, ValueError, RuntimeError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
        detail = (error.stderr or "").strip() if isinstance(error, subprocess.CalledProcessError) else str(error)
        message = f"VAVE could not start local main.\n\n{detail or str(error)}"
        if sys.stderr is not None:
            print(message, file=sys.stderr)
        elif os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, message, "VAVE shortcut", 0x10)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
