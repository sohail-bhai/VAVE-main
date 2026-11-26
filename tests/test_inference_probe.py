"""The doctor's live inference probe: a model list can lie about a brain.

The failure that motivated it: /api/tags listed every model while every
generate call 500-ed - llama-server.exe was missing from the install. The
probe runs one tiny completion and classifies honestly.
"""

import io
import json
import unittest
import unittest.mock
import urllib.error

import assistant.doctor as doctor


class _FakeBody(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class InferenceProbeTests(unittest.TestCase):
    def _patched_urlopen(self, body: bytes):
        response = _FakeBody(body)

        def fake(request, timeout=None):
            return response

        return unittest.mock.Mock(side_effect=fake)

    def test_healthy_server_passes(self):
        body = json.dumps({"response": "OK. How can I assist?"}).encode()
        with unittest.mock.patch("urllib.request.urlopen",
                                 self._patched_urlopen(body)):
            result = doctor.check_ollama_inference()
        self.assertEqual(doctor.OK, result["status"])

    def test_missing_engine_is_a_failure_naming_the_repair(self):
        error = urllib.error.HTTPError(
            "http://localhost:11434/api/generate", 500, "ISE", None,
            _FakeBody(b'{"error":"error starting llama-server: llama-server '
                      b'binary not found"}'))
        with unittest.mock.patch("urllib.request.urlopen",
                                 unittest.mock.Mock(side_effect=error)):
            result = doctor.check_ollama_inference()
        self.assertEqual(doctor.FAIL, result["status"])
        self.assertIn("ollama.com", result["fix"])
        self.assertIn("cannot start", result["detail"])

    def test_empty_answer_is_a_warning(self):
        body = json.dumps({"response": ""}).encode()
        with unittest.mock.patch("urllib.request.urlopen",
                                 self._patched_urlopen(body)):
            result = doctor.check_ollama_inference()
        self.assertEqual(doctor.WARN, result["status"])

    def test_opt_in_by_default(self):
        """Startup and tests never fire the probe; CLI doctor does."""
        with unittest.mock.patch.object(doctor, "check_ollama_inference",
                                        return_value=doctor._result(
                                            "Brain inference", doctor.OK, "x")) as probe:
            doctor.run_checks(include_packages=False)
            probe.assert_not_called()
            doctor.run_checks(include_packages=False, include_inference=True)
            probe.assert_called_once()


if __name__ == "__main__":
    unittest.main()
