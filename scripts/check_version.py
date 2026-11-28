"""Enforce one version across the sources (stability plan section 3).

The Python package (pyproject.toml) and the installer
(build/installer.iss) must agree before anything is built: a drifted
version was one of the release findings. ``build.bat`` runs this before
PyInstaller, so a mismatch fails the build instead of shipping it.

    python scripts/check_version.py
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def versions() -> tuple:
    package_text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    installer_text = (ROOT / "build" / "installer.iss").read_text(encoding="utf-8")
    package = re.search(r'^version = "([^"]+)"', package_text,
                        re.MULTILINE).group(1)
    setup = re.search(r'#define AppVersion "([^"]+)"', installer_text).group(1)
    return package, setup


def main() -> int:
    package, setup = versions()
    if package != setup:
        print(f"Version mismatch: pyproject.toml says {package} but "
              f"build/installer.iss says {setup}. Fix one before building.")
        return 1
    print(f"Version {package} matches across pyproject.toml and installer.iss.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
