"""Acoustic barge-in: talking over VAVE stops VAVE talking.

Ctrl+Shift+Space (assistant.interrupter) is the keyboard interrupt. This is the
same thing without the keyboard: while VAVE is speaking, a monitor watches the
microphone's level and interrupts the reply the moment somebody starts talking
over it.

The monitor is deliberately small, and decoupled from the speaker in both
directions:

* it reads raw PCM and compares one RMS number against a threshold, so nothing
  is recognised, kept, or sent anywhere;
* the level that drives the orb during playback is the synthetic playback
  pulse in speech.py - this monitor never feeds it, so a noisy room cannot make
  the orb dance;
* it only watches while something is being said, and stands aside entirely
  while the voice loop is listening. One microphone, one owner.

A loud enough sound for long enough is what counts: the threshold and the
number of consecutive chunks are settings, and an interrupt is rate-limited so
a clatter cannot chop a reply into pieces.

Settings:
    barge_in_enabled        (bool)  watch for someone talking over the reply
    barge_in_threshold      (float) RMS above which that counts as talking
    barge_in_confirm_chunks (int)   loud chunks in a row before interrupting
    barge_in_cooldown       (float) seconds between two interrupts
"""

from __future__ import annotations

import logging
import threading
from assistant.reliability import lifecycle
import time
from contextlib import contextmanager

logger = logging.getLogger(__name__)

DEFAULT_THRESHOLD = 0.40
DEFAULT_CONFIRM_CHUNKS = 3
DEFAULT_COOLDOWN = 2.0
# How far above the room's own noise somebody has to speak to count. A fan or
# a busy street lifts the bar instead of stopping the reply every minute.
NOISE_FLOOR_MULTIPLIER = 3.0
NOISE_FLOOR_SMOOTHING = 0.05


def _enabled() -> bool:
    from assistant.config import get_setting
    return (bool(get_setting("barge_in_enabled", True))
            and get_setting("microphone_muted", False) is not True)


def _setting(name, default, cast=float):
    from assistant.config import get_setting
    try:
        return cast(get_setting(name, default))
    except (TypeError, ValueError):
        return default


@contextmanager
def open_microphone():
    """The microphone to watch. Only levels are read; nothing is recognised.

    Yields a ``read()`` that returns one chunk of raw 16-bit PCM.
    """
    from assistant.speech import _get_speech_recognition_module

    sr = _get_speech_recognition_module()
    index = _setting("microphone_index", -1, int)
    source = sr.Microphone(device_index=index) if index >= 0 else sr.Microphone()
    with source:
        stream = getattr(source, "stream", None)
        if stream is None or not callable(getattr(stream, "read", None)):
            raise RuntimeError("The microphone has no readable stream.")
        chunk = int(getattr(source, "CHUNK", 1024) or 1024)

        def read():
            try:
                return stream.read(chunk, exception_on_overflow=False)
            except TypeError:
                return stream.read(chunk)

        yield read


class BargeInMonitor:
    """Watches the microphone while VAVE speaks, and interrupts when it hears
    somebody talking over the reply."""

    def __init__(self, on_interrupt=None, open_stream=None, clock=None):
        self._on_interrupt = on_interrupt
        self._open_stream = open_stream or open_microphone
        self._clock = clock or time.monotonic
        self._noise_floor = 0.0
        self._speaking = threading.Event()
        self._suspended = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self._last_fire = 0.0

    # -- lifecycle ---------------------------------------------------------

    @lifecycle.serialized
    def start(self) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return True
        if not _enabled():
            logger.info("[VAVE] Acoustic barge-in is switched off in config.")
            return False
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="vave-barge-in")
        lifecycle.start_thread(f"barge_in:{id(self)}", self._thread, self._stop.set)
        logger.info("[VAVE] Acoustic barge-in watching the microphone.")
        return True

    def stop(self) -> None:
        self._stop.set()
        self._speaking.clear()
        thread = self._thread
        if thread is not None and thread.is_alive():
            if thread is threading.current_thread():
                return
            thread.join(timeout=2.0)

    def note_speech_started(self) -> None:
        """Something is being said: this is when a person can talk over it."""
        if not _enabled():
            return
        self._speaking.set()

    def note_speech_finished(self) -> None:
        self._speaking.clear()

    def suspend(self) -> None:
        """Stand aside while somebody else owns the microphone."""
        self._suspended.set()
        self._speaking.clear()

    def resume(self) -> None:
        self._suspended.clear()

    # -- watching ----------------------------------------------------------

    def _run(self) -> None:
        while not self._stop.is_set():
            if not self._speaking.is_set():
                self._speaking.wait(0.25)
                continue
            if self._suspended.is_set() or not _enabled():
                self._stop.wait(0.25)
                continue
            try:
                with self._open_stream() as read_chunk:
                    if self._watch(read_chunk):
                        self._fire()
            except Exception as error:
                # No microphone, no barge-in. Stand down until the next thing
                # is said rather than spinning on a device that is not there.
                logger.info("[VAVE] Barge-in is not watching: %s", error)
                self._speaking.clear()
                self._stop.wait(1.0)

    def _watch(self, read_chunk) -> bool:
        from assistant.speech import compute_pcm_rms

        threshold = _setting("barge_in_threshold", DEFAULT_THRESHOLD)
        confirm = max(1, int(_setting("barge_in_confirm_chunks",
                                      DEFAULT_CONFIRM_CHUNKS, int)))
        loud = 0
        while (self._speaking.is_set() and not self._stop.is_set()
               and not self._suspended.is_set() and _enabled()):
            level = compute_pcm_rms(read_chunk(), 2)
            if level >= self._trigger_level(threshold):
                loud += 1
                if loud >= confirm:
                    return True
            else:
                loud = 0
                # Quiet is what the room sounds like when nobody is talking
                # over the reply; a rolling average of it is the noise floor.
                self._noise_floor += ((level - self._noise_floor)
                                      * NOISE_FLOOR_SMOOTHING)
        return False

    def _trigger_level(self, base) -> float:
        """The level somebody has to reach over this room's noise floor."""
        base = float(base)
        limit = max(base, self._noise_floor * NOISE_FLOOR_MULTIPLIER)
        # Never more than twice the setting: the floor informs the threshold,
        # it does not switch the feature off in a loud room.
        return min(limit, base * 2.0)

    def _fire(self) -> None:
        now = self._clock()
        cooldown = max(0.0, _setting("barge_in_cooldown", DEFAULT_COOLDOWN))
        if now - self._last_fire < cooldown:
            return
        self._last_fire = now
        self._speaking.clear()
        logger.info("[VAVE] Barge-in: someone is talking over the reply.")
        callback = self._on_interrupt or _default_interrupt
        try:
            callback()
        except Exception:
            logger.debug("Barge-in could not interrupt the reply",
                         exc_info=True)


def _default_interrupt() -> None:
    from assistant.speech import interrupt_speech
    interrupt_speech()


_monitor = BargeInMonitor()


def start() -> bool:
    return _monitor.start()


def stop() -> None:
    _monitor.stop()


def note_speech_started() -> None:
    _monitor.note_speech_started()


def note_speech_finished() -> None:
    _monitor.note_speech_finished()


def suspend() -> None:
    _monitor.suspend()


def resume() -> None:
    _monitor.resume()