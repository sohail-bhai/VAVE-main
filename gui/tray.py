"""The tray icon, so the dashboard can be closed without quitting VAVE.

pystray is optional: when it is not installed, or the platform has no tray,
`start_tray` returns None and the dashboard keeps its normal close behaviour.
Its callbacks run on pystray's own thread, so they must never touch Tk - the
app hands us functions that queue work with `gui.ui_queue`.
"""
from __future__ import annotations

from assistant.identity import PRODUCT
import logging
import threading
from pathlib import Path
from typing import Callable, Optional

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MARK_PATH = PROJECT_ROOT / "assets" / "branding" / "vave_mark_64.png"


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
               tooltip: str = f"{PRODUCT} — your AI, everywhere",
               on_mic_trigger: Optional[Callable[[], None]] = None,
               on_snap_corner: Optional[Callable[[str], None]] = None,
               on_toggle_focus: Optional[Callable[[], None]] = None
               ) -> Optional[TrayIcon]:
    """Start the tray icon in the background. None when unavailable.

    The mic, corner and Focus Mode entries are only shown when the app hands
    us a callback for them, so an app that has none keeps the old menu. Every
    callback runs on pystray's thread and must only queue work.
    """
    try:
        import pystray
    except Exception:
        logger.info("[VAVE] pystray is not installed; no tray icon.")
        return None

    try:
        image = _load_image()
        items = [pystray.MenuItem(f"Open {PRODUCT}", lambda *_: on_show(),
                                  default=True)]
        if on_mic_trigger is not None:
            items.append(pystray.MenuItem(
                f"Talk to {PRODUCT} (mic)", lambda *_: on_mic_trigger()))
        items.append(pystray.MenuItem("Show or hide the pill",
                                      lambda *_: on_toggle_presence()))
        if on_snap_corner is not None:
            from gui.overlay import CORNER_LABELS

            def _make_snap_action(corner_code: str):
                return lambda *_args: on_snap_corner(corner_code)

            items.append(pystray.MenuItem(
                "Snap to Corner",
                pystray.Menu(*[
                    pystray.MenuItem(label, _make_snap_action(code))
                    for code, label in CORNER_LABELS])))
        if on_toggle_focus is not None:
            items.append(pystray.MenuItem(
                "Focus Mode (25 min)", lambda *_: on_toggle_focus()))
        items.append(pystray.Menu.SEPARATOR)
        items.append(pystray.MenuItem(f"Quit {PRODUCT}", lambda *_: on_quit()))
        menu = pystray.Menu(*items)
        icon = pystray.Icon("vave", image, tooltip, menu)
    except Exception:
        logger.exception("Tray icon could not be created")
        return None

    thread = threading.Thread(target=icon.run, daemon=True, name="vave-tray")
    thread.start()
    logger.info("[VAVE] Tray icon started.")
    return TrayIcon(icon, thread)
