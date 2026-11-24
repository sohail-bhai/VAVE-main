"""The dashboard must not invent data.

Every list on the dashboard either comes from a real source or starts empty.
These tests pin that: seeded demo content must not creep back in.
"""

import threading
import unittest
from unittest import mock

from assistant import memory as vector_memory
from gui.store import AppStore


class StoreStartsEmptyTests(unittest.TestCase):
    def test_nothing_is_seeded(self):
        store = AppStore()

        self.assertEqual([], store.web_tasks)
        self.assertEqual([], store.memories)
        self.assertEqual([], store.ai_helpers)
        self.assertEqual([], store.system_logs)
        self.assertEqual([], store.notifications)
        self.assertEqual([], store.files)
        self.assertFalse(hasattr(store, "activity_logs"),
                         "invented activity timeline came back")

    def test_browser_progress_starts_idle(self):
        store = AppStore()

        self.assertEqual([], store.browser_progress["steps"])
        self.assertEqual("No web task yet", store.browser_progress["title"])

    def test_devices_are_this_computer_only(self):
        store = AppStore()

        self.assertEqual(1, len(store.devices))
        self.assertEqual("dev-local", store.devices[0]["id"])
        self.assertEqual("Online", store.devices[0]["status"])


class ThreadSafetyTests(unittest.TestCase):
    def test_a_worker_thread_never_updates_widgets_inline(self):
        """Subscribers are widgets; delivery from a worker must be queued."""
        store = AppStore()
        seen = []
        store.subscribe(lambda event, data: seen.append(event))

        with mock.patch("gui.ui_queue.post") as post:
            worker = threading.Thread(target=store.add_system_log,
                                      args=("from a worker",))
            worker.start()
            worker.join()

        self.assertEqual([], seen, "delivered on the worker thread")
        self.assertEqual(1, post.call_count)

        # What was queued still reaches subscribers when the poll runs it.
        post.call_args[0][0]()
        self.assertEqual(["system_log_added"], seen)

    def test_main_thread_delivery_stays_synchronous(self):
        store = AppStore()
        seen = []
        store.subscribe(lambda event, data: seen.append(event))

        store.add_system_log("from the main thread")

        self.assertEqual(["system_log_added"], seen)


class MemoryBridgeTests(unittest.TestCase):
    def test_refresh_memories_reads_the_vector_store(self):
        store = AppStore()
        with mock.patch.object(vector_memory, "list_memories",
                               return_value=[{"id": "a1", "fact": "Likes tea"}]):
            store.refresh_memories()

        self.assertEqual([{"id": "a1", "fact": "Likes tea",
                           "source": "Saved memory"}], store.memories)

    def test_a_failed_read_keeps_what_is_already_on_screen(self):
        # A momentary vector-store fault must not look like deleted memories.
        store = AppStore()
        store.memories = [{"id": "old", "fact": "stale", "source": "x"}]
        with mock.patch.object(vector_memory, "list_memories",
                               side_effect=RuntimeError("chroma down")):
            store.refresh_memories()

        self.assertEqual([{"id": "old", "fact": "stale", "source": "x"}],
                         store.memories)

    def test_forget_memory_deletes_from_the_vector_store(self):
        store = AppStore()
        store.memories = [{"id": "a1", "fact": "Likes tea", "source": "Saved"}]
        with mock.patch.object(vector_memory, "forget_memory",
                               return_value=True) as forget:
            store.forget_memory("a1")

        forget.assert_called_once_with("a1")
        self.assertEqual([], store.memories)

    def test_list_memories_is_empty_when_memory_is_disabled(self):
        with mock.patch.object(vector_memory, "_memory_enabled", False):
            self.assertEqual([], vector_memory.list_memories())
            self.assertFalse(vector_memory.forget_memory("anything"))


class HelperBridgeTests(unittest.TestCase):
    def test_refresh_helpers_reads_the_control_plane(self):
        helper = mock.Mock()
        helper.name = "Coding Assistant"
        helper.capabilities = ["files", "shell", "browser", "extra"]
        helper.status = mock.Mock(value="working")
        plane = mock.Mock()
        plane.list_helpers.return_value = [helper]

        store = AppStore()
        with mock.patch("assistant.control.service.get_control_plane",
                        return_value=plane):
            store.refresh_helpers()

        self.assertEqual([{"name": "Coding Assistant", "status": "Working",
                           "description": "files, shell, browser"}],
                         store.ai_helpers)

    def test_refresh_helpers_clears_when_the_plane_is_unreachable(self):
        store = AppStore()
        store.ai_helpers = [{"name": "Ghost", "status": "Ready", "description": ""}]
        with mock.patch("assistant.control.service.get_control_plane",
                        side_effect=RuntimeError("no plane")):
            store.refresh_helpers()

        self.assertEqual([], store.ai_helpers)


if __name__ == "__main__":
    unittest.main()
