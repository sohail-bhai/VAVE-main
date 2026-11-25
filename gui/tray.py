"""The tray icon, so the dashboard can be closed without quitting TEJAS.

pystray is optional: when it is not installed, or the platform has no tray,
`start_tray` returns None and the dashboard keeps its normal close behaviour.
Its callbacks run on pystray's own thread, so they must never touch Tk - the
app hands us functions that queue work with `gui.ui_queue`.
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Callable, Optional

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MARK_PATH = PROJECT_ROOT / "assets" / "branding" / "tejas_mark_64.png"


class TrayIcon:
    """A thin wrapper so the app can stop the icon without knowing pystray."""

    def __init__(self, icon, thread):
        self._icon = icon
        self._thread = thread

    def stop(self) -> None:
        try:
            self._icon.stop()
        except Exception:
            logger.debug("Tray icon did not stop cleanly", exc_info=True)

    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())


def _load_image():
    from PIL import Image

    if MARK_PATH.exists():
        return Image.open(MARK_PATH).convert("RGB")
    # A mark is nicer, but the tray entry must exist even without the asset.
    return Image.new("RGB", (64, 64), "#B4712B")


def start_tray(on_show: Callable[[], None],
               on_toggle_presence: Callable[[], None],
               on_quit: Callable[[], None],
               tooltip: str = "TEJAS — your AI, everywhere") -> Optional[TrayIcon]:
    """Start the tray icon in the background. None when unavailable."""
    try:
        import pystray
    except Exception:
        logger.info("[TEJAS] pystray is not installed; no tray icon.")
        return None

    try:
        image = _load_image()
        menu = pystray.Menu(
            pystray.MenuItem("Open TEJAS", lambda *_: on_show(), default=True),
            pystray.MenuItem("Show or hide the pill",
                             lambda *_: on_toggle_presence()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit TEJAS", lambda *_: on_quit()),
        )
        icon = pystray.Icon("tejas", image, tooltip, menu)
    except Exception:
        logger.exception("Tray icon could not be created")
        return None

    thread = threading.Thread(target=icon.run, daemon=True, name="tejas-tray")
    thread.start()
    logger.info("[TEJAS] Tray icon started.")
    return TrayIcon(icon, thread)
