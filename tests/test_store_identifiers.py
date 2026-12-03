"""SQLite cannot bind an identifier, so the shape is checked first.

`_has_column` interpolates the table and column into `PRAGMA table_info`.
Migrations pass constants, but the function must refuse a name that is not
one rather than let it become SQL.
"""

import shutil
import tempfile
import unittest
from pathlib import Path

from assistant.control.store import ControlStore


class IdentifierTests(unittest.TestCase):

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="vave-ident-"))
        self.store = ControlStore(self.folder / "control.db")

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.folder, ignore_errors=True)

    def test_a_real_name_is_accepted(self):
        self.assertTrue(self.store._has_column("tasks", "id"))
        self.assertFalse(self.store._has_column("tasks", "no_such_column"))

    def test_a_statement_smuggled_into_a_table_name_is_refused(self):
        with self.assertRaises(ValueError):
            self.store._has_column("tasks; DROP TABLE tasks", "id")
        with self.assertRaises(ValueError):
            self.store._has_column("tasks) --", "id")

    def test_a_statement_smuggled_into_a_column_name_is_refused(self):
        with self.assertRaises(ValueError):
            self.store._has_column("tasks", "id); DROP TABLE tasks --")


if __name__ == "__main__":
    unittest.main()
