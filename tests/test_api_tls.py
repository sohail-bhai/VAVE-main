"""Tests for local self-signed HTTPS/TLS generation and LocalServer TLS wiring."""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cryptography import x509

from assistant.api import tls
from assistant.api.server import LocalServer


class ApiTlsTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.mkdtemp(prefix="vave-tls-test-")

    def tearDown(self):
        shutil.rmtree(self.tempdir, ignore_errors=True)

    def test_ensure_local_tls_cert_generates_and_reuses_valid_cert(self):
        cert_dir = Path(self.tempdir) / "tls"
        cert1, key1 = tls.ensure_local_tls_cert(cert_dir=cert_dir, host_ips=["127.0.0.1", "192.168.1.50"])
        self.assertTrue(cert1.exists())
        self.assertTrue(key1.exists())

        cert_obj = x509.load_pem_x509_certificate(cert1.read_bytes())
        san = cert_obj.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        dns_names = san.get_values_for_type(x509.DNSName)
        ips = [str(ip) for ip in san.get_values_for_type(x509.IPAddress)]
        self.assertIn("localhost", dns_names)
        self.assertIn("127.0.0.1", ips)
        self.assertIn("192.168.1.50", ips)

        # Second call reuses existing non-expiring certificate without regenerating.
        first_bytes = cert1.read_bytes()
        cert2, key2 = tls.ensure_local_tls_cert(cert_dir=cert_dir)
        self.assertEqual(cert1, cert2)
        self.assertEqual(key1, key2)
        self.assertEqual(first_bytes, cert2.read_bytes())

    def test_local_server_scheme_and_uvicorn_ssl_kwargs(self):
        srv_plain = LocalServer(host="127.0.0.1", port=8798, tls_enabled=False)
        self.assertEqual("http", srv_plain.scheme)
        self.assertEqual(["http://127.0.0.1:8798"], srv_plain.urls())

        srv_tls = LocalServer(host="127.0.0.1", port=8799, tls_enabled=True)
        self.assertEqual("https", srv_tls.scheme)
        self.assertEqual(["https://127.0.0.1:8799"], srv_tls.urls())

        cert_file = Path(self.tempdir) / "c.crt"
        key_file = Path(self.tempdir) / "k.key"
        cert_file.write_text("cert", encoding="utf-8")
        key_file.write_text("key", encoding="utf-8")

        fake_uvicorn = mock.MagicMock()
        fake_server_inst = mock.MagicMock(started=True)
        fake_uvicorn.Server.return_value = fake_server_inst
        with mock.patch.dict("sys.modules", {"uvicorn": fake_uvicorn}), \
                mock.patch("assistant.api.tls.ensure_local_tls_cert", return_value=(cert_file, key_file)), \
                mock.patch.object(srv_tls, "_port_in_use", return_value=False), \
                mock.patch("assistant.api.app.create_app", return_value=mock.Mock()):
            started = srv_tls.start(timeout=1.0)
        self.assertTrue(started)
        kwargs = fake_uvicorn.Config.call_args.kwargs
        self.assertEqual(str(cert_file), kwargs["ssl_certfile"])
        self.assertEqual(str(key_file), kwargs["ssl_keyfile"])


if __name__ == "__main__":
    unittest.main()
