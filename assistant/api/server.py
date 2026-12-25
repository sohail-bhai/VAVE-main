"""Run the control plane inside the desktop app.

The desktop app and the phone should be looking at the same tasks, the same
approvals and the same files. They are when they share one control plane, so
the API runs in this process rather than beside it - starting it from the GUI
is what makes the phone a client of *this* computer instead of a second,
unrelated VAVE.

Nothing here is reachable without pairing, and the pairing code is issued
directly by the same security object the API checks tokens against, so no code
travels over the network to be produced.
"""

import asyncio
import logging
import socket
import sys
import threading
from assistant.reliability import lifecycle
import time

logger = logging.getLogger(__name__)


def create_api_event_loop() -> asyncio.AbstractEventLoop:
    """Create the API event loop; guard Windows Proactor socket close on RST.

    In CPython 3.13 on Windows, ``_ProactorBasePipeTransport._call_connection_lost``
    calls ``self._sock.shutdown(SHUT_RDWR)`` outside a ``try/except OSError``.
    When a peer resets the connection (``WinError 10054``), ``sock.close()``,
    ``server._detach()`` and ``_called_connection_lost = True`` are skipped,
    leaking the socket handle, stalling ``server.wait_closed()`` until
    ``timeout_graceful_shutdown``, and emitting unclosed-transport warnings.
    """
    if sys.platform != "win32":
        return asyncio.new_event_loop()

    from asyncio import proactor_events

    class _SafeProactorSocketTransport(proactor_events._ProactorSocketTransport):
        def _call_connection_lost(self, exc):
            if self._called_connection_lost:
                return
            try:
                self._protocol.connection_lost(exc)
            finally:
                sock = self._sock
                try:
                    if sock is not None and hasattr(sock, "shutdown") and sock.fileno() != -1:
                        sock.shutdown(socket.SHUT_RDWR)
                except OSError as err:
                    logger.debug("Skipped socket shutdown during close: %s", err)
                finally:
                    try:
                        if sock is not None:
                            sock.close()
                    finally:
                        self._sock = None
                        server = self._server
                        if server is not None:
                            server._detach(self)
                            self._server = None
                        self._called_connection_lost = True

    class _SafeProactorEventLoop(asyncio.ProactorEventLoop):
        def _make_socket_transport(self, sock, protocol, waiter=None,
                                   extra=None, server=None):
            return _SafeProactorSocketTransport(self, sock, protocol, waiter,
                                                extra, server)

    return _SafeProactorEventLoop()


class LocalServer:
    """The API, running in a background thread of the desktop app."""

    def __init__(self, host="0.0.0.0", port=8765, tls_enabled=None):
        self.host = host
        self.port = port
        if tls_enabled is None:
            try:
                from assistant.config import get_setting
                tls_enabled = bool(get_setting("api_tls_enabled", False))
            except Exception:
                tls_enabled = False
        self.tls_enabled = bool(tls_enabled)
        self._server = None
        self._app = None
        self._thread = None
        self._resource = None
        self._security = None
        self._error = ""

    @property
    def scheme(self):
        return "https" if self.tls_enabled else "http"

    def urls(self):
        """Printable scheme-qualified URLs for LAN or localhost clients."""
        return [f"{self.scheme}://{addr}" for addr in self.addresses()]

    # -- state -------------------------------------------------------------

    @property
    def running(self):
        server = self._server
        return bool(server is not None and getattr(server, "started", False))

    @property
    def error(self):
        """Why the last start failed, in words a person can act on."""
        return self._error

    def addresses(self):
        """What to type on the phone. Empty while bound to this machine only."""
        from assistant.api.app import local_addresses

        if self.host in ("127.0.0.1", "localhost"):
            return [f"127.0.0.1:{self.port}"]
        return [f"{address}:{self.port}" for address in local_addresses()]

    # -- lifecycle ---------------------------------------------------------

    @lifecycle.serialized
    def start(self, timeout=10.0):
        """Start listening. Returns True once the port is actually open."""
        if self.running:
            return True

        if self._thread is not None and self._thread.is_alive():
            return False
        self._error = ""
        try:
            import uvicorn

            from assistant.api.app import create_app
            from assistant.api.auth import ApiSecurity
            from assistant.control.service import get_control_plane
        except ModuleNotFoundError as missing:
            self._error = (f"{missing.name} is not installed. "
                           "Run: pip install -r requirements.txt")
            logger.warning("Cannot start the phone connection: %s", self._error)
            return False

        # Check the port before starting a thread. Uvicorn reports a bind
        # failure by logging and calling sys.exit, which raises SystemExit on
        # its own thread where nothing can catch it - the GUI would then wait
        # out the whole timeout and blame the wait rather than the port.
        busy = self._port_in_use()
        if busy:
            self._error = (f"Port {self.port} is already in use. Another copy of "
                           "ALINA, or another program, is using it.")
            logger.warning("Cannot start the phone connection: %s", self._error)
            return False

        plane = get_control_plane()
        # Held here as well as inside the app, so the GUI can mint a pairing
        # code without going back through HTTP to reach it.
        self._security = ApiSecurity(plane.store)

        ssl_kwargs = {}
        if self.tls_enabled:
            try:
                from assistant.api.tls import ensure_local_tls_cert
                cert_path, key_path = ensure_local_tls_cert()
                ssl_kwargs = {
                    "ssl_certfile": str(cert_path),
                    "ssl_keyfile": str(key_path),
                }
            except Exception as err:
                self._error = f"Could not prepare local TLS certificate: {err}"
                logger.warning("Cannot start HTTPS listener: %s", self._error)
                return False

        app = create_app(control=plane, security=self._security)
        self._app = app
        config = uvicorn.Config(app, host=self.host, port=self.port,
                                log_level="warning", lifespan="on",
                                loop="assistant.api.server:create_api_event_loop",
                                timeout_graceful_shutdown=3,
                                **ssl_kwargs)
        self._server = uvicorn.Server(config)
        # Uvicorn installs signal handlers by default, which only the main
        # thread may do.
        self._server.install_signal_handlers = lambda: None

        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="vave-api")
        self._resource = f"api:{id(self)}"
        try:
            lifecycle.start_thread(self._resource, self._thread, self._signal_stop)
        except BaseException:
            signal_fn = getattr(app.state, "signal_shutdown", None)
            if callable(signal_fn):
                signal_fn()
            app.state.notifier.close()
            self._app = None
            raise

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.running:
                logger.info("Phone connection listening on %s:%s", self.host, self.port)
                return True
            if self._error:
                return False
            time.sleep(0.05)

        self.stop()
        self._error = f"The server did not start within {int(timeout)} seconds."
        return False

    def _port_in_use(self):
        """True when something already holds our host and port."""
        import errno
        import socket

        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            # No SO_REUSEADDR here on purpose: we want to know whether a
            # listener is there, not whether we could share the address.
            probe.bind((self.host, self.port))
            return False
        except OSError as error:
            return error.errno in (errno.EADDRINUSE, errno.EACCES)
        finally:
            probe.close()

    def _run(self):
        try:
            self._server.run()
        except SystemExit:
            # How uvicorn reports a bind failure once it is already running.
            if not self._error:
                self._error = (f"Port {self.port} is already in use. Another copy "
                               "of ALINA, or another program, is using it.")
            logger.warning("Phone connection could not bind port %s", self.port)
        except OSError as error:
            # Almost always "address already in use", which is worth saying
            # exactly rather than as a generic failure.
            self._error = (f"Port {self.port} is already in use. Close whatever "
                           f"is using it, or choose another port.")
            logger.warning("Phone connection failed: %s", error)
        except Exception as error:               # pragma: no cover - defensive
            self._error = str(error)
            logger.exception("Phone connection stopped unexpectedly.")

    def _signal_stop(self):
        app = getattr(self, "_app", None)
        if app is not None:
            signal_fn = getattr(app.state, "signal_shutdown", None)
            if callable(signal_fn):
                try:
                    signal_fn()
                except Exception:
                    logger.debug("Could not signal app shutdown.", exc_info=True)
        if self._server is not None:
            self._server.should_exit = True

    def stop(self):
        """Stop listening. Paired phones keep their tokens for next time."""
        self._signal_stop()
        if self._thread is not None:
            if self._thread.ident is not None:
                self._thread.join(timeout=5)
            if self._thread.is_alive():
                self._error = "Server is still stopping"
                return
            if self._resource is not None:
                lifecycle.unregister(self._resource, self._thread)
        app = getattr(self, "_app", None)
        if app is not None and getattr(app.state, "notifier", None) is not None:
            app.state.notifier.close()
        self._server = None
        self._app = None
        self._thread = None

    # -- pairing -----------------------------------------------------------

    def pairing_code(self):
        """A code for a new phone, valid for a few minutes.

        Returns (code, seconds) or (None, 0) when the server is not running -
        the codes live in the running process, so there is nothing to give out
        before it starts.
        """
        if not self.running or self._security is None:
            return None, 0
        issued = self._security.issue_pairing_code()
        return issued["code"], issued["expires_in"]


_server = None


def get_local_server(host=None, port=None):
    """The one server the desktop app starts, created on first use."""
    global _server
    if _server is None:
        from assistant.config import get_setting

        # Loopback fallback, matching DEFAULT_CONFIG: the embedded server is for
        # this machine, and phone access is an explicit `--host 0.0.0.0`.
        _server = LocalServer(host=host or get_setting("api_host", "127.0.0.1"),
                              port=int(port or get_setting("api_port", 8765)))
    return _server
