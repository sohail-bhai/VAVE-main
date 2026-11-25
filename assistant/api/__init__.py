"""HTTP and WebSocket boundary for the TEJAS control plane.

Importing this package stays cheap on purpose. The desktop app imports
`assistant.api.server` just to be able to start the API on demand, and pulling
in the whole FastAPI application (about half a second) at import time made every
dashboard start pay for a server it may never run. Names are resolved on first
use instead.
"""

__all__ = ["API_VERSION", "create_app", "main"]


def __getattr__(name):
    if name in __all__:
        from assistant.api import app as _app
        return getattr(_app, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
