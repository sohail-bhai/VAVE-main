import logging
logger = logging.getLogger(__name__)

import io
import math
import os
import struct
import sys
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from assistant.config import (get_float_setting, get_int_setting,
                             get_setting)

MIC_CALIBRATED = False
_CALIBRATED_INDEX = None
_whisper_model = None
_whisper_device = "cuda"
_whisper_lock = threading.Lock()
_google_notice_shown = False
_speech_enabled = True
_voice_reply = ContextVar("voice_reply", default=False)
_engine = None
_recognizer = None
_speech_recognition_module = None
_listen_status_callback = None
_assistant_response_callback = None
_speech_error_callback = None
_speech_started_callback = None
_speech_finished_callback = None
_audio_level_callback = None
_tts_engine_lock = threading.Lock()
_active_pyttsx3_engine = None


def _set_active_pyttsx3(engine) -> None:
    """Register the active pyttsx3 engine so interrupt_speech can halt it."""
    global _active_pyttsx3_engine
    with _tts_engine_lock:
        _active_pyttsx3_engine = engine


def _stop_active_pyttsx3() -> None:
    """Stop any currently running pyttsx3 engine safely."""
    global _active_pyttsx3_engine
    with _tts_engine_lock:
        engine = _active_pyttsx3_engine
        _active_pyttsx3_engine = None
    if engine is not None:
        try:
            engine.stop()
        except Exception:
            logger.debug("Best-effort pyttsx3 stop failed; continuing.", exc_info=True)


def extract_wav_envelope(wav_path: str, step_ms: int = 50):
    """Compute normalized [0.0, 1.0] PCM RMS windows across a WAV file."""
    import wave

    levels = []
    try:
        with wave.open(wav_path, "rb") as wf:
            framerate = wf.getframerate()
            sampwidth = wf.getsampwidth()
            if framerate <= 0 or sampwidth != 2:
                return levels
            frames_per_step = max(1, int(framerate * max(10, step_ms) / 1000.0))
            while True:
                chunk = wf.readframes(frames_per_step)
                if not chunk:
                    break
                levels.append(compute_pcm_rms(chunk, 2))
    except Exception:
        logger.debug("Could not extract WAV envelope from %s", wav_path, exc_info=True)
    return levels


def extract_mp3_envelope(audio_path: str, step_ms: int = 50):
    """Decode an audio file via PyAV and compute PCM RMS amplitude windows."""
    levels = []
    try:
        import av

        target_rate = 16000
        chunk_bytes = max(2, int(target_rate * max(10, step_ms) / 1000.0) * 2)
        resampler = av.AudioResampler(format="s16", layout="mono", rate=target_rate)
        pcm_buf = bytearray()
        with av.open(audio_path) as container:
            for frame in container.decode(audio=0):
                for rframe in resampler.resample(frame):
                    pcm_buf.extend(bytes(rframe.planes[0])[: rframe.samples * 2])
                    while len(pcm_buf) >= chunk_bytes:
                        levels.append(compute_pcm_rms(bytes(pcm_buf[:chunk_bytes]), 2))
                        del pcm_buf[:chunk_bytes]
        if len(pcm_buf) >= 2:
            levels.append(compute_pcm_rms(bytes(pcm_buf), 2))
    except Exception:
        logger.debug("Could not extract MP3 envelope from %s", audio_path, exc_info=True)
    return levels


def extract_audio_envelope(audio_path: str, step_ms: int = 50):
    """Compute normalized RMS windows for WAV (stdlib) or encoded audio (PyAV)."""
    if str(audio_path).lower().endswith(".wav"):
        return extract_wav_envelope(audio_path, step_ms=step_ms)
    return extract_mp3_envelope(audio_path, step_ms=step_ms)


def _emit_wav_envelope(envelope, step_ms: int, stop_evt: threading.Event) -> None:
    """Stream timed RMS levels alongside winsound WAV playback."""
    start_ts = time.monotonic()
    step_sec = max(0.01, step_ms / 1000.0)
    try:
        while not stop_evt.is_set() and envelope:
            idx = int((time.monotonic() - start_ts) * 1000.0 / max(10, step_ms))
            if idx >= len(envelope):
                break
            _notify(_audio_level_callback, envelope[idx])
            stop_evt.wait(step_sec)
    finally:
        _notify(_audio_level_callback, 0.0)


def set_speech_event_hooks(
    status_callback=None,
    response_callback=None,
    error_callback=None,
    speech_started_callback=None,
    speech_finished_callback=None,
    audio_level_callback=None,
):
    global _listen_status_callback
    global _assistant_response_callback
    global _speech_error_callback
    global _speech_started_callback
    global _speech_finished_callback
    global _audio_level_callback

    _listen_status_callback = status_callback
    _assistant_response_callback = response_callback
    _speech_error_callback = error_callback
    _speech_started_callback = speech_started_callback
    _speech_finished_callback = speech_finished_callback
    _audio_level_callback = audio_level_callback


def compute_pcm_rms(pcm_bytes, sample_width=2):
    """Return normalized [0.0, 1.0] RMS amplitude for raw linear PCM audio."""
    if not pcm_bytes or sample_width != 2:
        return 0.0
    total_samples = len(pcm_bytes) // 2
    if total_samples <= 0:
        return 0.0
    step = max(1, total_samples // 256)
    sum_sq = 0.0
    count = 0
    for idx in range(0, total_samples, step):
        sample = struct.unpack_from("<h", pcm_bytes, idx * 2)[0]
        sum_sq += sample * sample
        count += 1
    if count == 0:
        return 0.0
    rms = math.sqrt(sum_sq / count) / 32768.0
    return min(1.0, max(0.0, rms * 3.5))


class _AudioMeterStream:
    """Wrap source.stream.read transiently to meter live microphone RMS."""

    def __init__(self, inner, sample_width, on_level):
        self._inner = inner
        self._sample_width = sample_width
        self._on_level = on_level

    def read(self, size):
        data = self._inner.read(size)
        if data and self._on_level is not None:
            _notify(self._on_level, compute_pcm_rms(data, self._sample_width))
        return data

    def __getattr__(self, name):
        return getattr(self._inner, name)


def clear_speech_event_hooks():
    set_speech_event_hooks()


def set_speech_enabled(enabled):
    global _speech_enabled
    _speech_enabled = bool(enabled)


def is_speech_enabled():
    return _speech_enabled


@contextmanager
def voice_reply():
    """Allow a reply to a spoken command to use the interruption mic."""
    token = _voice_reply.set(True)
    try:
        yield
    finally:
        _voice_reply.reset(token)


def _notify(callback, *args):
    if callback is None:
        return

    try:
        callback(*args)
    except Exception as error:
        logger.info("Speech callback error: %s", error)

def _barge_in(event):
    """Tell the acoustic barge-in monitor what the speaker is doing.

    A lazy import in both directions: the monitor lives beside this module
    and neither should have to import the other to be usable.
    """
    try:
        from assistant import barge_in
        getattr(barge_in, event)()
    except Exception:
        logger.debug("Barge-in monitor is not available", exc_info=True)


def _emit_listen_status(message, status_callback=None):
    _notify(status_callback, message)
    _notify(_listen_status_callback, message)


def _emit_speech_error(message, error=None, error_callback=None):
    _notify(error_callback, message, error)

    if error_callback is not _speech_error_callback:
        _notify(_speech_error_callback, message, error)


def _get_speech_recognition_module():
    global _speech_recognition_module

    if _speech_recognition_module is None:
        import speech_recognition as sr
        _speech_recognition_module = sr

    return _speech_recognition_module


def _apply_voice_settings(engine):
    voices = engine.getProperty("voices")

    if voices:
        female = next((v for v in voices if "zira" in str(v.id).lower()
                       or str(getattr(v, "gender", "")).lower() == "female"), voices[0])
        engine.setProperty("voice", female.id)

    engine.setProperty("rate", get_int_setting("voice_rate", 170))
    engine.setProperty("volume", get_float_setting("voice_volume", 1.0))


def _get_engine():
    # Deprecated
    pass

def _apply_recognizer_settings(recognizer):
    recognizer.dynamic_energy_threshold = True
    recognizer.pause_threshold = get_float_setting("normal_pause_seconds", 2.0)
    recognizer.phrase_threshold = 0.3
    recognizer.non_speaking_duration = 0.6

def _get_recognizer():
    global _recognizer

    if _recognizer is None:
        sr = _get_speech_recognition_module()
        _recognizer = sr.Recognizer()
        _apply_recognizer_settings(_recognizer)

    return _recognizer

def setup_voice():
    pass

_piper_voice = None

def _get_piper_voice():
    global _piper_voice
    if _piper_voice is None:
        try:
            from assistant import voice_pack
            voice_pack.ensure_on_path()
            from piper.voice import PiperVoice
            from assistant import paths as _paths
            voice_model_path = _paths.data_root() / "voices" / "en_US-ryan-medium.onnx"
            if voice_model_path.exists():
                logger.info("[VAVE] Loading Offline Piper TTS Voice Model...")
                _piper_voice = PiperVoice.load(str(voice_model_path))
        except ImportError:
            pass
    return _piper_voice

import queue
import threading

_speech_queue = queue.Queue(maxsize=64)
_speech_thread = None
_speech_stop_event = None
_generation = threading.Event()
_speech_lock = threading.RLock()
_pygame_lock = threading.Lock()
_edge_breaker = None


def _stop_pygame_mixer() -> None:
    """Stop active pygame music under a lock shared with the playback worker."""
    with _pygame_lock:
        import pygame

        if pygame.mixer.get_init():
            pygame.mixer.music.stop()


def _quit_pygame_mixer() -> None:
    """Tear down pygame mixer under a lock shared with interrupt_speech()."""
    with _pygame_lock:
        import pygame

        if pygame.mixer.get_init():
            pygame.mixer.quit()


def _get_edge_breaker():
    global _edge_breaker
    if _edge_breaker is None:
        from assistant.reliability.circuit_breaker import CircuitBreaker

        _edge_breaker = CircuitBreaker(
            failure_threshold=get_setting("reliability_failure_threshold", 3),
            recovery_seconds=get_setting("reliability_recovery_seconds", 300),
        )
    return _edge_breaker

_last_voice = "Idle"


def voice_status():
    return _last_voice


def _validate_wav_file(path: str) -> bool:
    """Validate WAV header, format, sample rate, channels, frame count & readability.

    Does NOT reject intentional short pauses or quiet speech; rejects truncated,
    empty, malformed headers, zero/out-of-range sample rates, and bad formats.
    """
    import wave

    try:
        if not path or not os.path.isfile(path) or os.path.getsize(path) <= 44:
            return False
        with wave.open(path, "rb") as wf:
            channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            nframes = wf.getnframes()
            comptype = wf.getcomptype()
            if (
                comptype != "NONE"
                or channels not in (1, 2)
                or sampwidth not in (1, 2, 3, 4)
                or not (8000 <= framerate <= 96000)
                or nframes <= 0
            ):
                return False
            expected_bytes = nframes * channels * sampwidth
            data_left = expected_bytes
            while data_left > 0:
                chunk = wf.readframes(min(4096, (data_left // (channels * sampwidth)) or 1))
                if not chunk:
                    return False
                data_left -= len(chunk)
        return True
    except (OSError, EOFError, wave.Error, ValueError):
        return False


def _offline_wav(text, path, engine):
    """Return False for the system engine, including synthesis failures."""
    global _last_voice
    if engine == "kokoro":
        try:
            from assistant.local_voice import synthesize
            voice = get_setting("kokoro_voice", "af_heart")
            synthesize(text, path, voice, get_int_setting("voice_rate", 170),
                       get_float_setting("voice_volume", 1.0), adaptive=True)
            if not _validate_wav_file(path):
                raise ValueError("Kokoro produced invalid or truncated WAV audio")
            _last_voice = f"Kokoro · {voice}"
            return True
        except Exception as exc:
            logger.info("Kokoro unavailable (%s). Trying system voice.", type(exc).__name__)
    elif engine != "system":
        try:
            import wave
            voice = _get_piper_voice()
            if voice:
                with wave.open(path, "wb") as stream:
                    voice.synthesize_wav(text, stream)
                if not _validate_wav_file(path):
                    raise ValueError("Piper produced invalid or truncated WAV audio")
                _last_voice = "Piper"
                return True
        except Exception as exc:
            logger.info("Piper unavailable (%s). Trying system voice.", type(exc).__name__)
    _last_voice = "System voice"
    return False


def _audio_worker(worker_queue=None, stop_event=None):
    global _last_voice
    import asyncio

    active_queue = worker_queue if worker_queue is not None else _speech_queue
    stopped = stop_event if stop_event is not None else threading.Event()

    while not stopped.is_set():
        item = active_queue.get()
        if item is None:
            active_queue.task_done()
            # Only exit on the sentinel belonging to this worker's own stop.
            if stopped.is_set():
                break
            continue
        text, start_cb, end_cb = item
        # The test harness can exercise enqueue and cancellation, but ordinary
        # tests must never play audio or contact a hosted synthesizer.
        if os.environ.get("VAVE_TEST_QUIET") and active_queue is _speech_queue:
            active_queue.task_done()
            continue
        cancelled = getattr(start_cb, "cancelled", _generation)

        def obsolete():
            return (
                cancelled.is_set()
                or stopped.is_set()
                or not _speech_enabled
                or get_setting("speech_enabled", True) is False
            )

        if obsolete():
            active_queue.task_done()
            continue

        file_id = str(uuid.uuid4())

        # Outside the repository and always removed: a failed playback used to
        # leave temp_speech_*.mp3 files behind, and a relative name landed them
        # in whatever directory the app was started from.
        temp_audio = os.path.join(tempfile.gettempdir(),
                                  f"vave_speech_{file_id}.mp3")
        temp_wav = os.path.join(tempfile.gettempdir(),
                                f"vave_speech_{file_id}.wav")

        choice = "system"
        try:
            from assistant.reliability.circuit_breaker import CircuitOpen

            choice = get_setting("voice_engine", "system")
            if (choice != "edge" or get_setting("online_speech_allowed", False) is not True
                    or not getattr(start_cb, "allow_online", False)):
                raise CircuitOpen("offline speech selected")
            breaker = _get_edge_breaker()
            if not breaker.allow():
                raise CircuitOpen("cloud speech circuit is open")
            import edge_tts
            import pygame

            async def _generate():
                try:
                    communicate = edge_tts.Communicate(text, "en-US-JennyNeural")
                    await communicate.save(temp_audio)
                finally:
                    # Allow aiohttp SSL transport callbacks on Windows ProactorEventLoop
                    # to close before asyncio.run tears down the loop.
                    await asyncio.sleep(0.25)

            asyncio.run(_generate())
            if obsolete():
                continue

            envelope = extract_audio_envelope(temp_audio, step_ms=50)
            with _pygame_lock:
                if obsolete():
                    continue
                pygame.mixer.init()
                pygame.mixer.music.load(temp_audio)
                pygame.mixer.music.set_volume(get_float_setting("voice_volume", 1.0))
                pygame.mixer.music.play()
                _last_voice = "Edge · online"
            env_stop = threading.Event()
            env_thread = None
            start_cb(text)

            if envelope and _audio_level_callback is not None:
                env_thread = threading.Thread(
                    target=_emit_wav_envelope,
                    args=(envelope, 50, env_stop),
                    daemon=True,
                    name="vave-mp3-envelope",
                )
                env_thread.start()
            try:
                tick_idx = 0
                while not obsolete():
                    with _pygame_lock:
                        busy = bool(pygame.mixer.get_init() and pygame.mixer.music.get_busy())
                    if not busy:
                        break
                    if env_thread is None and _audio_level_callback is not None:
                        # Fallback pulse if compressed audio envelope could not be decoded.
                        pulse = 0.45 + 0.35 * abs(math.sin(tick_idx * 0.7))
                        _notify(_audio_level_callback, min(1.0, pulse))
                    tick_idx += 1
                    pygame.time.Clock().tick(20 if env_thread is not None else 10)
            finally:
                env_stop.set()
                if env_thread is not None:
                    env_thread.join(timeout=0.3)
            breaker.record_success()
            _quit_pygame_mixer()
        except Exception as e:
            try:
                from assistant.reliability.circuit_breaker import CircuitOpen

                breaker = _get_edge_breaker()
                if not isinstance(e, CircuitOpen):
                    breaker.record_failure()
                    snapshot = breaker.snapshot()
                    if snapshot["failures"] == 1 or snapshot["state"] == "open":
                        logger.info(
                            "[VAVE] Cloud voice unavailable (%s; circuit=%s). "
                            "Using offline voice.",
                            type(e).__name__,
                            snapshot["state"],
                        )
            except Exception:
                logger.info("[VAVE] Cloud voice unavailable. Using offline voice.")
            try:
                if obsolete():
                    continue
                if _offline_wav(text, temp_wav, choice):
                    if obsolete():
                        continue
                    import winsound
                    envelope = extract_wav_envelope(temp_wav, step_ms=50)
                    env_stop = threading.Event()
                    env_thread = None
                    start_cb(text)
                    if envelope and _audio_level_callback is not None:
                        env_thread = threading.Thread(
                            target=_emit_wav_envelope,
                            args=(envelope, 50, env_stop),
                            daemon=True,
                            name="vave-wav-envelope",
                        )
                        env_thread.start()
                    try:
                        import wave
                        with wave.open(temp_wav, "rb") as wav:
                            fps = wav.getframerate()
                            if fps <= 0:
                                raise ValueError("Invalid WAV framerate")
                            duration = wav.getnframes() / fps
                        with _speech_lock:
                            if obsolete():
                                continue
                            winsound.PlaySound(temp_wav, winsound.SND_FILENAME | winsound.SND_ASYNC)
                        cancelled.wait(duration + 0.05)
                    finally:
                        env_stop.set()
                        if env_thread is not None:
                            env_thread.join(timeout=0.3)
                else:
                    # Hard fallback to built-in Windows pyttsx3
                    logger.debug("Using system speech synthesis")
                    import pyttsx3
                    engine = pyttsx3.init()
                    _apply_voice_settings(engine)
                    try:
                        engine.connect(
                            "started-word",
                            lambda _name=None, _location=None, _length=None: _notify(
                                _audio_level_callback, 0.78
                            ),
                        )
                    except Exception:
                        logger.debug("Best-effort pyttsx3 word hook skipped.", exc_info=True)
                    cadence_stop = threading.Event()

                    def _cadence_loop():
                        step_i = 0
                        try:
                            while not cadence_stop.is_set():
                                pulse = 0.35 + 0.35 * abs(math.sin(step_i * 0.8))
                                _notify(_audio_level_callback, min(1.0, pulse))
                                step_i += 1
                                cadence_stop.wait(0.075)
                        finally:
                            _notify(_audio_level_callback, 0.0)

                    cadence_thread = None
                    if _audio_level_callback is not None:
                        cadence_thread = threading.Thread(
                            target=_cadence_loop, daemon=True, name="vave-pyttsx3-cadence"
                        )
                    with _speech_lock:
                        if obsolete():
                            continue
                        _set_active_pyttsx3(engine)
                        engine.say(text)
                    if obsolete():
                        _set_active_pyttsx3(None)
                        continue
                    start_cb(text)
                    if cadence_thread is not None:
                        cadence_thread.start()
                    try:
                        engine.runAndWait()
                    finally:
                        cadence_stop.set()
                        if cadence_thread is not None:
                            cadence_thread.join(timeout=0.3)
                        _set_active_pyttsx3(None)
            except Exception as error:
                _last_voice = "Unavailable"
                logger.info("Speech output error: %s", type(error).__name__)

        finally:
            try:
                _quit_pygame_mixer()
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
            for path in (temp_audio, temp_wav):
                try:
                    os.remove(path)
                except OSError:
                    pass
            _notify(_audio_level_callback, 0.0)
            end_cb(text)
            active_queue.task_done()

def start_speech_thread():
    global _speech_thread, _speech_stop_event
    with _speech_lock:
        if _speech_thread is None or not _speech_thread.is_alive():
            stop_event = threading.Event()
            worker_queue = _speech_queue
            _speech_stop_event = stop_event
            _speech_thread = threading.Thread(
                target=_audio_worker,
                args=(worker_queue, stop_event),
                daemon=True,
                name="vave-speech-output",
            )
            try:
                from assistant.reliability import lifecycle

                lifecycle.start_thread("speech_output", _speech_thread, stop_speech_thread)
            except RuntimeError:
                # Runtime is closing (or a worker is already registered):
                # leave the thread unstarted and the slot clear.
                _speech_thread = None
                _speech_stop_event = None
                raise


def _drain_speech_queue(target_queue):
    """Pop pending items without running external callbacks inside _speech_lock."""
    drained = []
    while True:
        try:
            queued = target_queue.get_nowait()
        except queue.Empty:
            break
        drained.append(queued)
    return drained


def _finalize_drained_speech(target_queue, drained):
    """Notify end callbacks and balance task_done outside _speech_lock."""
    for queued in drained:
        if queued is not None:
            try:
                _, _, end_cb = queued
                end_cb(queued[0])
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
        target_queue.task_done()


def stop_speech_thread():
    """Interrupt, stop, and join speech worker."""
    global _speech_thread, _speech_stop_event, _speech_queue
    with _speech_lock:
        thread, _speech_thread = _speech_thread, None
        stop_event, _speech_stop_event = _speech_stop_event, None
        retired_queue = _speech_queue
        drained = _drain_speech_queue(retired_queue)
        # Swap in a clean queue so even if a timed-out old worker finishes
        # later, a fresh start_speech_thread() never contends on its sentinel.
        _speech_queue = queue.Queue(maxsize=64)
        if stop_event is not None:
            stop_event.set()
        if thread is not None and thread.is_alive():
            retired_queue.put(None)
    _finalize_drained_speech(retired_queue, drained)
    interrupt_speech()
    _barge_in("stop")
    if thread is not None and thread.is_alive() and thread is not threading.current_thread():
        thread.join(timeout=5)
    try:
        from assistant.reliability import lifecycle

        if thread is None or not thread.is_alive():
            lifecycle.unregister("speech_output", thread)
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)

def interrupt_speech():
    """Instantly clears the speech queue and stops any currently playing audio."""
    # 1. Clear queued speech under _speech_lock, then run callbacks outside it.
    with _speech_lock:
        global _generation
        _generation.set()
        _generation = threading.Event()
        active_queue = _speech_queue
        drained = _drain_speech_queue(active_queue)
    _finalize_drained_speech(active_queue, drained)

    # 2. Stop playing audio
    try:
        _stop_pygame_mixer()
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)

    if sys.platform == "win32":
        try:
            import winsound

            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    _stop_active_pyttsx3()
    _barge_in("note_speech_finished")
    logger.info("\n[VAVE] Audio Interrupted!\n")

def output_pending():
    return bool(_speech_queue.unfinished_tasks)


def safe_text(text):
    import re
    from assistant.events import _scrub_text
    return re.sub(r"(?i)\b(?:api[_ -]?key|password|access[_ -]?token|authorization|secret)\s*[:=]\s*[^\n]+",
                  "[redacted]", _scrub_text(str(text)))


def speak(text):
    text = safe_text(text)
    assistant_name = get_setting("assistant_name", "Alina")
    try:
        logger.info(f"{assistant_name.upper()}: {text}")
    except UnicodeEncodeError:
        encoding = sys.stdout.encoding or "utf-8"
        printable = text.encode(encoding, errors="replace").decode(encoding)
        logger.info(f"{assistant_name.upper()}: {printable}")
    _notify(_assistant_response_callback, text)

    origin = "voice"
    try:
        from assistant import call_context
        origin = call_context.get_origin()
    except Exception:
        logger.debug("Could not read the call origin; assuming voice.", exc_info=True)

    # Do not play audio out loud on laptop speakers for remote tasks
    # (mobile app, PWA, SMS/WhatsApp) or when speech is muted in runtime/config.
    if (
        origin in ("mobile", "sms", "whatsapp")
        or not _speech_enabled
        or get_setting("speech_enabled", True) is False
    ):
        return

    from assistant.personality import preferences
    if preferences()[0] == "quiet":
        return
    with _speech_lock:
        try:
            start_speech_thread()
        except RuntimeError:
            logger.debug("Speech worker unavailable (runtime stopping)")
            return
        target_queue = _speech_queue
        generation = _generation

    allow_barge_in = _voice_reply.get()
    playing = False

    def start_cb(t):
        nonlocal playing
        if playing:
            return
        playing = True
        _notify(_speech_started_callback, t)
        if allow_barge_in:
            _barge_in("start")
            _barge_in("note_speech_started")

    def end_cb(t):
        nonlocal playing
        if not playing:
            return
        playing = False
        if allow_barge_in:
            _barge_in("note_speech_finished")
        _notify(_speech_finished_callback, t)

    with _speech_lock:
        if generation.is_set() or target_queue is not _speech_queue:
            logger.warning("Speech cancelled during shutdown")
            return
        try:
            from assistant.speech_text import chunks
            start_cb.cancelled = generation
            start_cb.allow_online = (get_setting("online_speech_allowed", False) is True
                                     and get_setting("voice_engine", "system") == "edge"
                                     and "[redacted]" not in text and "***" not in text)
            for part in chunks(text):
                target_queue.put_nowait((part, start_cb, end_cb))
        except queue.Full:
            logger.warning("Speech queue full; declining new audio")

def _stt_engine():
    return str(get_setting("stt_engine", "auto") or "auto").lower()


def _local_stt_available():
    """Whether an offline recogniser can be used at all."""
    return active_engine() == "whisper"


def _online_stt_allowed() -> bool:
    """Explicit owner consent for sending microphone audio to online STT.

    Independent of `online_speech_allowed` (TTS) and always overridden by
    `cloud_routing_mode == "local_only"`.
    """
    local_only = str(get_setting("cloud_routing_mode", "auto") or "auto").lower() == "local_only"
    if local_only:
        return False
    return get_setting("online_stt_allowed", False) is True


def active_engine():
    """The recogniser `listen()` will really use: "whisper", "google" or
    "unavailable".

    `stt_engine = auto` prefers faster-whisper offline and only falls back to
    Google Web STT when `online_stt_allowed` is explicitly True and routing is
    not `local_only`. Never infers STT consent from `online_speech_allowed`.
    """
    engine = _stt_engine()
    allow_online = _online_stt_allowed()
    if engine == "google":
        return "google" if allow_online else "unavailable"
    try:
        from assistant import voice_pack
        voice_pack.ensure_on_path()
    except Exception:
        logger.debug("Voice pack check skipped", exc_info=True)
    import importlib.util
    if importlib.util.find_spec("faster_whisper") is not None:
        return "whisper"
    if engine == "auto" and allow_online:
        return "google"
    return "unavailable"


def _load_whisper(*, force_cpu=False):
    global _whisper_model, _whisper_device
    with _whisper_lock:
        if force_cpu and _whisper_device != "cpu":
            _whisper_device = "cpu"
            _whisper_model = None

        if _whisper_model is None:
            from assistant import voice_pack
            voice_pack.ensure_on_path()
            from faster_whisper import WhisperModel
            name = str(get_setting("whisper_model", "base.en") or "base.en")
            if _whisper_device == "cuda":
                try:
                    _whisper_model = WhisperModel(name, device="cuda",
                                                  compute_type="float16")
                except Exception:
                    _whisper_device = "cpu"
            if _whisper_model is None:
                _whisper_model = WhisperModel(name, device="cpu", compute_type="int8")
        return _whisper_model, _whisper_device


def _whisper_text(model, wav_data):
    segments, _info = model.transcribe(io.BytesIO(wav_data), language="en", vad_filter=True)
    return " ".join(str(segment.text or "").strip() for segment in segments).strip()


def transcribe_local(audio) -> str:
    """Offline transcription of captured audio. Empty string when unavailable."""
    if not _local_stt_available():
        return ""
    try:
        wav_data = audio.get_wav_data()
        model, device = _load_whisper()
        try:
            text = _whisper_text(model, wav_data)
        except Exception as error:
            if device != "cuda":
                raise
            # CUDA dependencies can fail when the segment iterator runs, and
            # the native layer does not always raise RuntimeError or OSError.
            logger.info("[VAVE] CUDA transcription failed, retrying on CPU: %s", error)
            model, _ = _load_whisper(force_cpu=True)
            return _whisper_text(model, wav_data)
        if not text and device == "cuda":
            # A GPU run can return silence for audio the CPU model hears.
            logger.info("[VAVE] CUDA returned an empty transcript, retrying on CPU")
            model, _ = _load_whisper(force_cpu=True)
            return _whisper_text(model, wav_data)
        return text
    except Exception as error:
        logger.info("[VAVE] Local speech recognition unavailable: %s", error)
        return ""


def _recognition_label(engine: str) -> str:
    """What the status line says about where the audio is going.

    Honest per engine: an explicit offline mode with no recogniser installed
    must not briefly claim "Google, online" before admitting it cannot
    transcribe at all.
    """
    return {"whisper": "Recognizing (local)",
            "google": "Recognizing (Google, online)"
            }.get(engine, "Recognition unavailable (nothing sent)")


def listen(
    timeout=8,
    max_phrase_time=None,
    pause_seconds=None,
    status_callback=None,
    error_callback=None,
):
    """
    Smart listening:
    - Starts listening when you speak.
    - Keeps listening while you speak.
    - Stops only after you pause for pause_seconds.
    """

    global MIC_CALIBRATED, _CALIBRATED_INDEX, _google_notice_shown
    if get_setting("microphone_muted", False) is True:
        _emit_listen_status("Microphone muted", status_callback)
        return ""

    try:
        sr = _get_speech_recognition_module()
        recognizer = _get_recognizer()
    except Exception as error:
        _emit_speech_error("Speech recognition package is not available.", error, error_callback)
        speak("Speech recognition is not available in this Python environment.")
        logger.info("Speech recognition import error: %s", error)
        return ""

    if max_phrase_time is None:
        max_phrase_time = get_int_setting("normal_max_phrase_time", 25)

    if pause_seconds is None:
        pause_seconds = get_float_setting("normal_pause_seconds", 2.0)

    old_pause_threshold = recognizer.pause_threshold
    recognizer.pause_threshold = pause_seconds

    # The recogniser owns the microphone from here to the transcript; the
    # barge-in monitor stands aside rather than fight it for the device.
    _barge_in("suspend")

    try:
        index = get_int_setting("microphone_index", -1)
        with (sr.Microphone(device_index=index) if index >= 0 else sr.Microphone()) as source:
            if not MIC_CALIBRATED or _CALIBRATED_INDEX != index:
                message = "Calibrating microphone"
                logger.info(f"{message}. Stay silent for 1 second...")
                _emit_listen_status(message, status_callback)
                recognizer.adjust_for_ambient_noise(source, duration=1)
                MIC_CALIBRATED = True
                _CALIBRATED_INDEX = index
                logger.info("Microphone ready.")

            logger.info("\nListening...")
            _emit_listen_status("Listening", status_callback)
            raw_stream = getattr(source, "stream", None)
            sample_width = getattr(source, "SAMPLE_WIDTH", 2)
            metered = (
                _audio_level_callback is not None
                and raw_stream is not None
                and callable(getattr(raw_stream, "read", None))
            )
            if metered:
                source.stream = _AudioMeterStream(
                    raw_stream, sample_width, _audio_level_callback)
            try:
                audio = recognizer.listen(
                    source,
                    timeout=timeout,
                    phrase_time_limit=max_phrase_time
                )
            finally:
                if metered:
                    source.stream = raw_stream
                    _notify(_audio_level_callback, 0.0)

        if get_setting("microphone_muted", False) is True:
            return ""
        logger.info("Recognizing...")
        engine = active_engine()
        # The status line names where the audio is going, so a default install
        # cannot look as private as an offline one.
        _emit_listen_status(_recognition_label(engine), status_callback)

        # Prefer the offline recogniser when the user has it installed; the
        # transcript never leaves the machine in that case. Google stays the
        # fallback for the default install, which has no whisper model - and
        # the first time that happens the log says so instead of staying quiet.
        command = transcribe_local(audio) if engine == "whisper" else ""
        if not command and engine == "google":
            if not _online_stt_allowed():
                _emit_listen_status("Online speech recognition disabled", status_callback)
                return ""
            if _stt_engine() == "auto" and not _google_notice_shown:
                _google_notice_shown = True
                logger.warning(
                    "[VAVE] speech is going to Google's recogniser because "
                    "online_stt_allowed is enabled and faster-whisper is not "
                    "installed, so audio leaves this machine.")
            command = recognizer.recognize_google(audio)
        if not command and engine == "unavailable":
            _emit_listen_status("Speech recognition unavailable (nothing sent)", status_callback)
            speak("Speech recognition is not available offline, and online recognition is disabled.")
            return ""
        if not command:
            # A phrase was captured but nothing came back: either the audio
            # held no words or the engine failed on it. Google reports the
            # same situation as UnknownValueError, and staying silent here
            # left the user talking to nothing (QA follow-up).
            _emit_listen_status("Could not understand", status_callback)
            speak("Sorry, I could not understand. Please try again.")
            return ""
        command = command.lower().strip()

        logger.info("You: %s", safe_text(command))
        return command

    except sr.WaitTimeoutError:
        logger.info("No speech detected.")
        _emit_listen_status("No speech detected", status_callback)
        return ""

    except sr.UnknownValueError as error:
        _emit_listen_status("Could not understand", status_callback)
        _emit_speech_error("Could not understand speech.", error, error_callback)
        speak("Sorry, I could not understand. Please try again.")
        return ""

    except sr.RequestError as error:
        _emit_speech_error("Speech recognition service is not working.", error, error_callback)
        speak("Speech recognition service is not working. Please check your internet.")
        return ""

    except Exception as error:
        _emit_speech_error("Microphone error occurred.", error, error_callback)
        speak("Microphone error occurred.")
        logger.info("Microphone error: %s", error)
        return ""

    finally:
        recognizer.pause_threshold = old_pause_threshold
        _barge_in("resume")
