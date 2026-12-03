"""One dependency list is the source; the others must not drift.

The project carries three: `requirements.txt` (what a person installs),
`requirements.lock` (the exact tree CI and the release use) and
`pyproject.toml` (what `pip install vave` pulls). They were maintained by
hand, so a dependency added to one could be missing from another and only
show up in an install that failed somewhere else.
"""

import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _name(requirement):
    """The distribution name of one requirement line, without extras/spans."""
    text = requirement.strip()
    for marker in ("[", ">", "<", "=", "!", "~", ";", " "):
        text = text.split(marker)[0]
    return text.strip().lower()


def _names(path):
    """(names, optional names) from one requirements file.

    A line marked `# optional:` installs when it can (a native library it
    needs may be missing) so the lock, built from the reference venv, does
    not have to carry it. The marker is the declaration, not a silence in
    this test.
    """
    names, optional = set(), set()
    for line in (ROOT / path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        name = _name(line)
        if name:
            names.add(name)
            if "optional:" in line:
                optional.add(name)
    return names, optional


class DependencyListTests(unittest.TestCase):

    def setUp(self):
        with open(ROOT / "pyproject.toml", "rb") as handle:
            self.project = tomllib.load(handle)["project"]
        self.requirements, self.optional = _names("requirements.txt")
        self.lock, _ = _names("requirements.lock")

    def test_every_declared_dependency_is_in_requirements_txt(self):
        missing = sorted({_name(item) for item in self.project["dependencies"]}
                         - self.requirements)

        self.assertEqual([], missing,
                         "add it to requirements.txt (the install document)")

    def test_every_requirement_is_in_the_lock(self):
        missing = sorted(self.requirements - self.optional - self.lock)

        self.assertEqual([], missing,
                         "regenerate requirements.lock with "
                         "python scripts/lock_requirements.py")

    def test_the_console_script_is_declared(self):
        self.assertEqual("main:main", self.project["scripts"]["vave"])


if __name__ == "__main__":
    unittest.main()
