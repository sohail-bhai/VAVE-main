"""Files both ways on the phone bridge: documents in, shared files out.

A document lands in data/inbox under a safe name and never past the size
cap; an outbound file goes through files.resolve() and is capped at 50 MB.
"""

import os
import tempfile
import unittest
from unittest import mock

from assistant import telegram_sync


class SendDocumentTests(unittest.TestCase):

    def test_document_upload_uses_the_document_field_and_endpoint(self):
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
            handle.write(b"%PDF-1.4 fake")
            path = handle.name
        self.addCleanup(os.unlink, path)

        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = b'{"ok": true}'
        with mock.patch("urllib.request.urlopen", return_value=response) as urlopen:
            sent = telegram_sync.send_telegram_document("123:real", "42", path)

        self.assertTrue(sent)
        request = urlopen.call_args[0][0]
        self.assertIn("/sendDocument", request.full_url)
        self.assertIn(b'name="document"', request.data)
        self.assertIn(b"name=\"chat_id\"", request.data)

    def test_an_unresolved_token_never_reaches_the_network(self):
        with mock.patch("urllib.request.urlopen") as urlopen:
            self.assertFalse(telegram_sync.send_telegram_document(
                "secret://telegram_bot_token", "42", "whatever.pdf"))
        urlopen.assert_not_called()


class IncomingDocumentTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        patcher = mock.patch.object(telegram_sync, "INBOX_DIR", self.tmp)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _document(self, name="report.pdf", size=1024):
        return {"file_name": name, "file_size": size, "file_id": "f1"}

    def test_document_is_saved_under_a_safe_name(self):
        with mock.patch.object(telegram_sync, "_download_telegram_file",
                               return_value=b"payload"):
            reply = telegram_sync._handle_incoming_document(
                "123:real", "42", self._document(name="../ev..il%.pdf"))
        self.assertIn("Saved to data/inbox/", reply)
        saved = os.listdir(self.tmp)
        self.assertEqual(1, len(saved))
        self.assertNotIn("..", saved[0])
        self.assertNotIn("%", saved[0])

    def test_name_collisions_get_a_counter(self):
        with mock.patch.object(telegram_sync, "_download_telegram_file",
                               return_value=b"payload"):
            telegram_sync._handle_incoming_document("123:real", "42", self._document())
            reply = telegram_sync._handle_incoming_document("123:real", "42", self._document())
        self.assertIn("(1)", reply)
        self.assertEqual(2, len(os.listdir(self.tmp)))

    def test_oversized_document_is_refused_before_downloading(self):
        with mock.patch.object(telegram_sync, "_download_telegram_file") as download:
            reply = telegram_sync._handle_incoming_document(
                "123:real", "42", self._document(size=30 * 1024 * 1024))
        download.assert_not_called()
        self.assertIn("25 MB limit", reply)
        self.assertEqual([], os.listdir(self.tmp))

    def test_a_failed_download_saves_nothing(self):
        with mock.patch.object(telegram_sync, "_download_telegram_file",
                               return_value=None):
            reply = telegram_sync._handle_incoming_document(
                "123:real", "42", self._document())
        self.assertIn("Could not download", reply)
        self.assertEqual([], os.listdir(self.tmp))


class OutboundFileTests(unittest.TestCase):

    def test_a_path_outside_the_shares_is_refused_with_the_reason(self):
        from assistant.files import FileAccessError
        with mock.patch("assistant.files.resolve",
                        side_effect=FileAccessError("outside the folders you shared")):
            reply = telegram_sync._send_file_to_chat("123:real", "42", "C:\\x.pdf")
        self.assertIn("outside the folders", reply)

    def test_a_directory_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("assistant.files.resolve",
                           return_value=__import__("pathlib").Path(tmp)):
            reply = telegram_sync._send_file_to_chat("123:real", "42", tmp)
        self.assertIn("not a file", reply)

    def test_a_shared_file_is_sent_as_a_document(self):
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
            handle.write(b"pdf")
            path = handle.name
        self.addCleanup(os.unlink, path)
        with mock.patch("assistant.files.resolve",
                        return_value=__import__("pathlib").Path(path)), \
                mock.patch.object(telegram_sync, "send_telegram_document",
                                  return_value=True) as send:
            reply = telegram_sync._send_file_to_chat("123:real", "42", path)
        self.assertIn("Sent", reply)
        send.assert_called_once()

    def test_oversized_files_are_refused(self):
        with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as handle:
            handle.write(b"xxxxxxxxxx")
            path = handle.name
        self.addCleanup(os.unlink, path)
        with mock.patch("assistant.files.resolve",
                        return_value=__import__("pathlib").Path(path)), \
                mock.patch.object(telegram_sync, "MAX_SEND_BYTES", 1):
            reply = telegram_sync._send_file_to_chat("123:real", "42", path)
        self.assertIn("50 MB", reply)


if __name__ == "__main__":
    unittest.main()
