"""Phase 2F ownership, isolation, failure and resource regressions."""
import errno
import gc
import json
import queue
import tempfile
import threading
import time
import unittest
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from assistant import brief_push, call_context, config, confirm, events
from assistant.reliability import lifecycle


class OwnershipTests(unittest.TestCase):
    def test_concurrent_starts_and_repeated_stop(self):
        self.addCleanup(brief_push.stop)
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda _: brief_push.start(), range(32)))
        workers = [t for t in threading.enumerate() if t.name == "vave-brief-push"]
        self.assertEqual(len(workers), 1)
        brief_push.stop()
        brief_push.stop()
        self.assertFalse(workers[0].is_alive())

    def test_partial_start_releases_reservation(self):
        worker = threading.Thread(target=lambda: None)
        with mock.patch.object(worker, "start", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                lifecycle.start_thread("failed-start", worker, lambda: None)
        self.assertFalse(any(r["name"] == "failed-start" for r in lifecycle.snapshot()))

    def test_stuck_worker_remains_visible_and_blocks_duplicate(self):
        gate = threading.Event()
        worker = threading.Thread(target=gate.wait, args=(5,))
        with mock.patch.object(lifecycle, "_resources", {}):
            lifecycle.start_thread("stuck", worker, lambda: None)
            try:
                self.assertEqual(lifecycle.shutdown_all(0)[0]["state"], "degraded")
                with self.assertRaises(RuntimeError):
                    lifecycle.start_thread("stuck", threading.Thread(), lambda: None)
            finally:
                gate.set()
                worker.join(2)
            self.assertFalse(lifecycle.shutdown_all(1))

    def test_invalid_config_never_removes_production_budget(self):
        for value in (0, -1, "invalid", float("inf")):
            with mock.patch.object(config, "get_setting", return_value=value):
                budget = call_context.OrchestrationBudget.from_config()
            self.assertGreater(budget.remaining(), 0)
            self.assertTrue(all(n > 0 for n in budget.limits.values()))

    def test_shutdown_denies_pending_confirmation(self):
        broker = confirm.ConfirmationBroker()
        broker.configure(events.EventBus())
        answers = []
        with mock.patch.object(confirm, "_broker", broker), mock.patch(
                "assistant.approvals.consume_grant", return_value=False):
            worker = threading.Thread(target=lambda: answers.append(
                broker._ask_async_channel("synthetic", "mobile")))
            worker.start()
            deadline = time.monotonic() + 2
            while not broker.list_pending() and time.monotonic() < deadline:
                time.sleep(0.01)
            confirm.cancel_pending()
            worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertEqual(answers, [False])
            self.assertEqual(broker.list_pending(), [])

    def test_form_worker_shutdown_releases_thread_and_cancels_pending(self):
        from assistant.browser.session import BrowserSession
        session = BrowserSession()
        for _ in range(4):
            thread = session._worker.call(threading.current_thread)
            session.close()
            self.assertFalse(thread.is_alive())
        entered, release = threading.Event(), threading.Event()
        with ThreadPoolExecutor(max_workers=2) as pool:
            active = pool.submit(session._worker.call, lambda: (entered.set(), release.wait(3)))
            self.assertTrue(entered.wait(2))
            owner = session._worker._thread
            closing = pool.submit(session.close)
            self.assertTrue(session._worker._stop.wait(2))
            release.set()
            active.result(2)
            closing.result(2)
            self.assertFalse(owner.is_alive())

    def test_channel_queue_burst_is_bounded(self):
        from assistant.channels import base
        pending = queue.Queue(maxsize=4)
        with mock.patch.object(base, "_command_queue", pending):
            with ThreadPoolExecutor(max_workers=8) as pool:
                replies = list(pool.map(base._enqueue_command, map(str, range(100))))
        self.assertEqual(pending.qsize(), 4)
        self.assertEqual(replies.count(None), 96)

    def test_failed_publish_preserves_primary_and_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text('{"known": true}', encoding="utf-8")
            with mock.patch.object(config, "CONFIG_FILE", path):
                backup = config._config_backup_path()
                self.assertEqual(backup.parent, path.parent)
                for code in (errno.ENOSPC, errno.EACCES):
                    with mock.patch.object(config.os, "replace", side_effect=OSError(code, "write")):
                        with self.assertRaises(OSError):
                            config.save_config({"known": False}, create_backup=False)
                    self.assertTrue(json.loads(path.read_text())["known"])
                    self.assertFalse(list(path.parent.glob("*.tmp")))
                backup.write_text('{"saved": true}', encoding="utf-8")
                path.write_text("{", encoding="utf-8")
                config.save_config({"known": True})
                self.assertTrue(json.loads(backup.read_text())["saved"])

    def test_live_loopback_disconnect_and_shutdown(self):
        from assistant.api.server import LocalServer
        from assistant.control.service import reset_control_plane
        from websockets.sync.client import connect
        server = LocalServer(host="127.0.0.1", port=0, tls_enabled=False)
        self.addCleanup(reset_control_plane)
        self.addCleanup(server.stop)
        with mock.patch("assistant.api.app.get_setting", side_effect=lambda k, d=None:
                        False if k == "auto_resume_tasks" else d):
            self.assertTrue(server.start(), server.error)
            owner = server._thread
            port = server._server.servers[0].sockets[0].getsockname()[1]
            for _ in range(3):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=3) as response:
                    self.assertTrue(json.load(response)["ok"])
                with connect(f"ws://127.0.0.1:{port}/ws/activity", open_timeout=3, close_timeout=2):
                    pass
            with connect(f"ws://127.0.0.1:{port}/ws/activity", open_timeout=3, close_timeout=2):
                server.stop()
            self.assertFalse(owner.is_alive())
            self.assertFalse(server.running)
            gc.collect()

    def test_local_server_with_open_sse_stream_drains_promptly_on_stop(self):
        from assistant.api.server import LocalServer
        from assistant.control.service import reset_control_plane

        server = LocalServer(host="127.0.0.1", port=0, tls_enabled=False)
        self.addCleanup(reset_control_plane)
        self.addCleanup(server.stop)
        with mock.patch("assistant.api.app.get_setting", side_effect=lambda k, d=None:
                        False if k == "auto_resume_tasks" else d):
            self.assertTrue(server.start(), server.error)
            owner = server._thread
            port = server._server.servers[0].sockets[0].getsockname()[1]

            opened = threading.Event()
            stream_errors = []

            def _read_sse():
                try:
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    with opener.open(
                        f"http://127.0.0.1:{port}/api/events/stream", timeout=5
                    ) as resp:
                        for line in resp:
                            if b"event: connected" in line:
                                opened.set()
                except Exception as exc:
                    stream_errors.append(exc)

            client_thread = threading.Thread(target=_read_sse, daemon=True)
            client_thread.start()
            self.assertTrue(opened.wait(timeout=3.0), "SSE stream did not connect")

            started = time.monotonic()
            server.stop()
            elapsed = time.monotonic() - started
            client_thread.join(timeout=3.0)

            self.assertLess(elapsed, 2.5, f"SSE stop took {elapsed:.2f}s")
            self.assertFalse(owner.is_alive())
            self.assertFalse(server.running)
            self.assertFalse(client_thread.is_alive())
            self.assertEqual([], stream_errors)
            gc.collect()

    def test_executor_shutdown_prevents_release_claim_after_store_close(self):
        from assistant.control.executor import TaskExecutor
        from assistant.control.service import ControlPlane
        from assistant.control.store import ControlStore

        with tempfile.TemporaryDirectory() as folder:
            store = ControlStore(Path(folder) / "control.db")
            plane = ControlPlane(store=store)
            step_started = threading.Event()
            allow_finish = threading.Event()
            uncaught = []
            orig_hook = threading.excepthook

            def capture(args):
                uncaught.append(args)

            threading.excepthook = capture
            try:
                def runner(instruction, context):
                    step_started.set()
                    allow_finish.wait(timeout=2.0)
                    return "Done."

                executor = TaskExecutor(plane=plane, runner=runner, max_attempts=1)
                task = executor.start("Slow teardown check", steps=["Step 1"])
                self.assertTrue(step_started.wait(timeout=2.0))
                allow_finish.set()
                # Closing the store immediately after completion must drain the
                # executor worker thread before clearing SQLite _connection.
                store.close()
                self.assertEqual([], uncaught)
                self.assertFalse(any(t.is_alive() for t in executor._threads.values()))
            finally:
                threading.excepthook = orig_hook
                store.close()

    def test_shutdown_runtime_closes_and_resets_shared_secret_store(self):
        import os
        from assistant import bootstrap
        from assistant.control import secrets

        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.dict(os.environ, {"VAVE_DATA_DIR": folder}):
                secrets.reset_shared_store()
                first_store = secrets._shared_secret_store()
                first_store.put("probe_key", "probe_secret_val")
                remaining = bootstrap.shutdown_runtime()
                self.assertEqual([], remaining)
                self.assertIsNone(secrets._shared_store)
                reopened = secrets._shared_secret_store()
                self.assertIsNot(first_store, reopened)
                self.assertEqual("probe_secret_val", reopened.reveal("probe_key"))
                secrets.reset_shared_store()

    def test_windows_proactor_transport_detaches_and_closes_on_winerror_10054(self):
        import sys
        import warnings
        from assistant.api.server import create_api_event_loop

        if sys.platform != "win32":
            self.skipTest("Windows ProactorEventLoop specific")

        loop = create_api_event_loop()
        try:
            sock = mock.Mock()
            sock.fileno.return_value = 42
            sock.shutdown.side_effect = ConnectionResetError(
                10054, "An existing connection was forcibly closed by the remote host"
            )
            sock.getsockname.return_value = ("127.0.0.1", 8765)
            sock.getpeername.return_value = ("127.0.0.1", 50000)
            protocol = mock.Mock()
            fake_server = mock.Mock()
            transport = loop._make_socket_transport(
                sock, protocol, server=fake_server
            )
            # Clear pending loop read callbacks triggered by construction using a
            # direct call to _call_connection_lost without touching real IOCP.
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always", ResourceWarning)
                transport._call_connection_lost(None)
                self.assertTrue(transport._called_connection_lost)
                self.assertIsNone(transport._sock)
                protocol.connection_lost.assert_called_once_with(None)
                sock.shutdown.assert_called_once()
                sock.close.assert_called_once()
                fake_server._detach.assert_called_once_with(transport)
                del transport
                gc.collect()
            self.assertEqual([], [w for w in caught if issubclass(w.category, ResourceWarning)])
        finally:
            loop.close()
