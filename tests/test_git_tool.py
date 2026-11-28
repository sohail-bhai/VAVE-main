"""The git tool commits explicit paths only and asks before pushing.

Pins the code-review hardening of git_auto_commit_and_push: no blanket
`git add .`, no commit without named paths, and no push without the
confirmation broker's yes.
"""

import unittest
from unittest import mock


def _fake_shell(responses):
    """A _run_shell stand-in answering from a {subcommand: (out, err, code)} map."""
    def run(command):
        key = command[1] if len(command) > 1 else ""
        out, err, code = responses.get(key, ("", "", 0))
        return out, err, code
    return run


class GitToolTests(unittest.TestCase):
    def setUp(self):
        from assistant import dev_tools
        self.tool = dev_tools
        patch = mock.patch("assistant.dev_tools.speak")
        patch.start()
        self.addCleanup(patch.stop)

    def test_no_paths_refuses_and_lists_pending(self):
        seen = []

        def run(command):
            seen.append(list(command))
            return " M a.py\n?? b.py", "", 0

        with mock.patch.object(self.tool, "_run_shell", run), \
                mock.patch("assistant.confirm.ask") as ask, \
                mock.patch("assistant.ai_brain.query_local_llm_chat") as llm:
            result = self.tool.git_auto_commit_and_push(push=True)

        self.assertIn("Which paths", result)
        self.assertIn("a.py", result)
        # Only `git status` ran: nothing staged, committed, or pushed.
        self.assertEqual([["git", "status", "--short"]], seen)
        llm.assert_not_called()
        ask.assert_not_called()

    def test_explicit_paths_are_what_get_committed(self):
        seen = []

        def run(command):
            seen.append(list(command))
            if command[1] == "diff":
                return "diff --git a/a.py b/a.py", "", 0
            return "", "", 0

        with mock.patch.object(self.tool, "_run_shell", run), \
                mock.patch("assistant.ai_brain.query_local_llm_chat",
                           return_value={"content": "update a"}):
            result = self.tool.git_auto_commit_and_push(paths=["a.py"])

        self.assertIn("a.py", result)
        self.assertIn(["git", "add", "--", "a.py"], seen)
        commit = next(c for c in seen if c[:2] == ["git", "commit"])
        self.assertEqual(["--", "a.py"], commit[-2:])
        self.assertNotIn("push", [c[1] for c in seen if len(c) > 1])

    def test_a_path_with_no_changes_is_not_committed(self):
        seen = []

        def run(command):
            seen.append(list(command))
            return "", "", 0

        with mock.patch.object(self.tool, "_run_shell", run), \
                mock.patch("assistant.ai_brain.query_local_llm_chat") as llm:
            result = self.tool.git_auto_commit_and_push(paths=["a.py"])

        self.assertEqual("No changes to commit.", result)
        self.assertNotIn("commit", [c[1] for c in seen if len(c) > 1])
        llm.assert_not_called()

    def test_push_needs_a_confirmed_yes(self):
        for approved, expect_push in ((False, False), (True, True)):
            seen = []

            def run(command):
                seen.append(list(command))
                if command[1] == "diff":
                    return "diff --git a/a.py b/a.py", "", 0
                return "", "", 0

            with mock.patch.object(self.tool, "_run_shell", run), \
                    mock.patch("assistant.ai_brain.query_local_llm_chat",
                               return_value={"content": "update a"}), \
                    mock.patch("assistant.call_context.get_origin",
                               return_value="desktop"), \
                    mock.patch("assistant.confirm.ask",
                               return_value=approved) as ask:
                result = self.tool.git_auto_commit_and_push(push=True,
                                                            paths=["a.py"])

            pushed = "push" in [c[1] for c in seen if len(c) > 1]
            self.assertEqual(expect_push, pushed, result)
            ask.assert_called_once()

    def test_a_string_path_is_accepted(self):
        seen = []

        def run(command):
            seen.append(list(command))
            if command[1] == "diff":
                return "diff --git a/x.py b/x.py", "", 0
            return "", "", 0

        with mock.patch.object(self.tool, "_run_shell", run), \
                mock.patch("assistant.ai_brain.query_local_llm_chat",
                           return_value={"content": "update x"}):
            self.tool.git_auto_commit_and_push(paths="x.py")

        self.assertIn(["git", "add", "--", "x.py"], seen)


if __name__ == "__main__":
    unittest.main()
