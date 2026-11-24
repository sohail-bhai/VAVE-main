"""B3: scheduled routines are edited from the Settings page, not JSON.

The editor's behaviour is testable without a Tk window: the add/toggle/
delete methods read the config store through get_setting and write
through the page's _write_routines, so the tests stub exactly those two
seams and observe what gets written.
"""
import unittest
from unittest import mock


class _Entry:
    def __init__(self, value=""):
        self._value = value

    def get(self):
        return self._value


class _Label:
    def __init__(self):
        self.text = ""
        self.text_color = None

    def configure(self, **kwargs):
        self.text = kwargs.get("text", self.text)
        self.text_color = kwargs.get("text_color", self.text_color)


def _build_page(name="", command="", every=""):
    import gui.pages.settings_page as sp
    page = object.__new__(sp.SettingsPage)
    page._routine_name = _Entry(name)
    page._routine_command = _Entry(command)
    page._routine_every = _Entry(every)
    page._routine_note = _Label()
    return sp, page


def _store_mocks(initial, written):
    """Stub the config store read and the page's write seam."""
    import gui.pages.settings_page as sp

    get_patch = mock.patch.object(
        sp, "get_setting",
        side_effect=lambda k, d=None:
            list(initial) if k == "scheduled_routines" else d)
    write_patch = mock.patch.object(
        sp.SettingsPage, "_write_routines",
        side_effect=lambda v: written.append(list(v)))
    return get_patch, write_patch


class AddRoutineTests(unittest.TestCase):
    def _run(self, initial, name="", command="", every=""):
        sp, page = _build_page(name, command, every)
        written = []
        get_patch, write_patch = _store_mocks(initial, written)
        with get_patch as _g, write_patch as _w:
            page._add_routine()
        return written, page._routine_note

    def test_valid_routine_is_saved(self):
        written, _ = self._run([], name="morning brief",
                               command="read my emails", every="30")
        self.assertEqual(1, len(written[0]))
        self.assertEqual("morning brief", written[0][0]["name"])
        self.assertEqual(30.0, written[0][0]["every_minutes"])
        self.assertEqual(True, written[0][0]["enabled"])

    def test_missing_command_is_refused_with_a_reason(self):
        written, note = self._run([], name="x", command="", every="30")
        self.assertEqual([], written)
        self.assertIn("command", note.text)

    def test_duplicate_name_is_refused(self):
        initial = [{"name": "news", "command": "read my emails",
                    "every_minutes": 60, "enabled": True}]
        written, note = self._run(initial, name="news",
                                  command="tell the time", every="10")
        self.assertEqual([], written)
        self.assertIn("already exists", note.text)

    def test_interval_below_minimum_is_refused(self):
        written, note = self._run([], name="x", command="y", every="0.5")
        self.assertEqual([], written)
        self.assertIn("least 1", note.text)

    def test_non_numeric_interval_is_refused(self):
        written, note = self._run([], name="x", command="y", every="soon")
        self.assertEqual([], written)
        self.assertIn("least 1", note.text)


class ToggleAndDeleteTests(unittest.TestCase):
    def _toggle(self, initial, name):
        sp, page = _build_page()
        written = []
        get_patch, write_patch = _store_mocks(initial, written)
        with get_patch as _g, write_patch as _w:
            page._toggle_routine(name)
        return written[0] if written else None

    def _delete(self, initial, name):
        sp, page = _build_page()
        written = []
        get_patch, write_patch = _store_mocks(initial, written)
        with get_patch as _g, write_patch as _w:
            page._delete_routine(name)
        return written[0] if written else None

    def test_toggle_disables_then_enables(self):
        routine = {"name": "news", "command": "c", "every_minutes": 60,
                   "enabled": True}
        disabled = self._toggle([routine], "news")
        self.assertEqual(False, disabled[0]["enabled"])
        enabled = self._toggle([dict(routine, enabled=False)], "news")
        self.assertEqual(True, enabled[0]["enabled"])

    def test_delete_removes_only_that_routine(self):
        raw = [{"name": "news", "command": "c", "every_minutes": 60},
               {"name": "backup", "command": "d", "every_minutes": 120}]
        remaining = self._delete(raw, "news")
        self.assertEqual(1, len(remaining))
        self.assertEqual("backup", remaining[0]["name"])

    def test_unknown_name_deletes_nothing(self):
        raw = [{"name": "news", "command": "c", "every_minutes": 60}]
        remaining = self._delete(raw, "ghost")
        self.assertEqual(1, len(remaining))
        self.assertEqual("news", remaining[0]["name"])


if __name__ == "__main__":
    unittest.main()


class StaleStatePruneTests(unittest.TestCase):
    """Deleting a routine must not leave its timestamp in the state file."""

    def test_state_keys_are_pruned_to_live_routines(self):
        from assistant import routines
        state = {"live": 10.0, "deleted": 5.0, "also_deleted": 7.0}
        with mock.patch.object(routines, "load_routines",
                               return_value=[{"name": "live", "command": "c",
                                              "every_minutes": 1}]), \
                mock.patch.object(routines, "_load_state",
                                  return_value=dict(state)), \
                mock.patch.object(routines, "_save_state") as save, \
                mock.patch("assistant.file_lock.locked",
                           mock.MagicMock()), \
                mock.patch.object(routines, "due",
                                  return_value=[{"name": "live",
                                                 "command": "c",
                                                 "every_minutes": 1}]):
            routines.run_due(lambda command: None, now=100.0)
        saved = save.call_args[0][0]
        self.assertEqual({"live"}, set(saved))
