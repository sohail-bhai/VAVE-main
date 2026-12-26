import logging
logger = logging.getLogger(__name__)

import json
import threading
import pyaudio
import numpy as np
import time

# How long after a detection a command still counts as "that detection was
# real". The engine pauses itself for one listen, so a command that arrives
# later than this belongs to something else.
OUTCOME_WINDOW_SECONDS = 20.0
# Minimum spacing between back-to-back wake-word triggers to suppress echoes.
_WAKEWORD_COOLDOWN_SECONDS = 2.0

# The one model every openwakeword build ships. Used when a configured
# bundled name is missing from this build.
FALLBACK_WAKE_WORD = "hey_jarvis"

_wakeword_thread = None
_wakeword_active = False
_wakeword_callback = None
_wakeword_stop = threading.Event()
_wakeword_lock = threading.RLock()

def _load_wakeword_model():
    """Build an openwakeword model, or return None with a plain-English reason.

    The old code hard-coded "hey_vave", which is not one of the pretrained
    models openwakeword ships, so every startup threw "Could not find
    pretrained model". The model is now configurable and defaults to a real
    bundled one; a custom-trained file can be pointed at by path. Anything that
    goes wrong here disables hands-free mode quietly rather than crashing the
    thread.
    """
    from openwakeword.model import Model

    from assistant.config import get_setting
    choice = str(get_setting("wakeword_model", "hey_jarvis")).strip() or "hey_jarvis"

    # A path to a custom-trained model is used as-is; a bare name is a bundled
    # model. The pinned openwakeword (0.5.1) ships every model with the package,
    # so there is nothing to fetch; newer versions expose a downloader, so we
    # fetch on demand only when that function actually exists.
    import os
    is_path = choice.lower().endswith((".onnx", ".tflite")) or os.path.exists(choice)
    if not is_path:
        import openwakeword
        downloader = getattr(getattr(openwakeword, "utils", None),
                             "download_models", None)
        if callable(downloader):
            try:
                downloader([choice])
            except Exception as e:
                logger.info(f"[VAVE] Could not fetch wake word model '{choice}': {e}")

    def _build(name):
        return Model(wakeword_models=[name], inference_framework="onnx")

    try:
        model = _build(choice)
    except Exception as e:
        # A bundled name that this openwakeword build does not ship (the old
        # default "hey_vave" was exactly that) should not silently turn
        # hands-free off: fall back to the model every build bundles, and say
        # so once. A custom .onnx path is the user's own choice, so a missing
        # file there fails closed instead of loading something else.
        if is_path or choice == FALLBACK_WAKE_WORD:
            logger.info(f"[VAVE] Wake word model '{choice}' unavailable ({e}); "
                        "hands-free mode disabled. Set 'wakeword_model' in "
                        "config to a bundled name (e.g. hey_jarvis) or a .onnx "
                        "file.")
            return None
        logger.info(f"[VAVE] Wake word model '{choice}' unavailable ({e}); "
                    f"falling back to '{FALLBACK_WAKE_WORD}'.")
        try:
            model = _build(FALLBACK_WAKE_WORD)
        except Exception as fallback_error:
            logger.info(f"[VAVE] Fallback wake word model '{FALLBACK_WAKE_WORD}' "
                        f"unavailable too ({fallback_error}); hands-free mode "
                        "disabled.")
            return None
        logger.info(f"[VAVE] Wake word ready. Listening model: "
                    f"'{FALLBACK_WAKE_WORD}'.")
        return model

    logger.info(f"[VAVE] Wake word ready. Listening model: '{choice}'.")
    return model


def _wakeword_worker():
    try:
        # The model is loaded on the first active pass, not at thread start.
        # openwakeword pulls in scikit-learn (about 1.5s of CPU), and a paused
        # engine - which is what the dashboard starts with until the user turns
        # hands-free on - must cost nothing at startup.
        owwModel = None
        threshold = 0.6
        audio = None
        last_detection_at = 0.0

        from assistant.config import get_setting
        from assistant.reliability.circuit_breaker import CircuitBreaker
        breaker = CircuitBreaker(
            failure_threshold=get_setting("reliability_failure_threshold", 3),
            recovery_seconds=get_setting("reliability_recovery_seconds", 300),
        )
        FORMAT = pyaudio.paInt16
        CHANNELS = 1
        RATE = 16000
        CHUNK = 1280

        while not _wakeword_stop.is_set():
            if not _wakeword_active or get_setting("microphone_muted", False) is True:
                _wakeword_stop.wait(0.5)
                continue
            if not breaker.allow():
                _wakeword_stop.wait(1.0)
                continue

            if owwModel is None:
                owwModel = _load_wakeword_model()
                if owwModel is None:
                    return
                from assistant.config import get_setting
                threshold = float(get_setting("wakeword_threshold", 0.6))
            if audio is None:
                audio = pyaudio.PyAudio()

            mic_stream = None
            try:
                from assistant.config import get_int_setting
                index = get_int_setting("microphone_index", -1)
                mic_stream = audio.open(format=FORMAT, channels=CHANNELS, rate=RATE, input=True,
                                        input_device_index=index if index >= 0 else None,
                                        frames_per_buffer=CHUNK)
                breaker.record_success()
                logger.info("[VAVE] Wake word listening started.")

                while (_wakeword_active and not _wakeword_stop.is_set()
                       and get_setting("microphone_muted", False) is not True):
                    data = np.frombuffer(mic_stream.read(CHUNK, exception_on_overflow=False), dtype=np.int16)
                    from assistant.speech import output_pending
                    if output_pending():
                        reset_fn = getattr(owwModel, "reset", None)
                        if callable(reset_fn):
                            try:
                                reset_fn()
                            except Exception:
                                logger.debug("wakeword model reset skipped", exc_info=True)
                        continue
                    prediction = owwModel.predict(data)

                    # Only one model is loaded, so the top score is that model's.
                    score = max(prediction.values()) if prediction else 0.0
                    now = time.monotonic()
                    if score > threshold and (now - last_detection_at) >= _WAKEWORD_COOLDOWN_SECONDS:
                        if (not _wakeword_active or _wakeword_stop.is_set()
                                or get_setting("microphone_muted", False) is True):
                            break
                        last_detection_at = now
                        logger.info(f"\n[VAVE] Wake word detected! (Score: {score})")
                        record_detection(score, get_setting("wakeword_model", ""))
                        if _wakeword_callback:
                            # We MUST close stream before callback so the main microphone can be used by speech_recognition
                            mic_stream.stop_stream()
                            mic_stream.close()
                            mic_stream = None

                            _wakeword_callback()

                        # Interruptible pause so shutdown is immediate.
                        _wakeword_stop.wait(1.0)
                        break

                # If _wakeword_active became false or muted during the inner loop
            except Exception as e:
                breaker.record_failure()
                # Reset PortAudio on stream failure so reconnected / changed devices are visible on retry.
                if audio is not None:
                    try:
                        audio.terminate()
                    except Exception:
                        logger.debug("PyAudio terminate after stream error failed", exc_info=True)
                    audio = None
                snapshot = breaker.snapshot()
                if snapshot["failures"] == 1 or snapshot["state"] == "open":
                    logger.warning(
                        "[WakeWord] Microphone unavailable: %s (circuit=%s, failures=%s)",
                        e,
                        snapshot["state"],
                        snapshot["failures"],
                    )
                delay = min(30.0, float(2 ** min(snapshot["failures"], 5)))
                _wakeword_stop.wait(delay)
            finally:
                if mic_stream is not None:
                    try:
                        if not mic_stream.is_stopped():
                            mic_stream.stop_stream()
                        mic_stream.close()
                    except Exception:
                        logger.debug("Best-effort step failed; continuing.", exc_info=True)

    except ImportError:
        logger.info("[VAVE] openwakeword not installed. Hands-free mode disabled.")
    except Exception as e:
        logger.info(f"[VAVE] Failed to start wake word engine: {e}")
    finally:
        if audio is not None:
            try:
                audio.terminate()
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)

def set_callback(callback):
    """Remember what to call on detection without starting the engine."""
    global _wakeword_callback
    _wakeword_callback = callback


# -- measurement ---------------------------------------------------------
# A wake word is a classifier with a threshold, and the only honest way to
# choose the threshold is to know how often it fires at nothing. Every
# detection and what came of it is one line in a small log, because the answer
# cannot be reconstructed after the fact: "it woke up a lot last week" is what
# a user says when there is no number.

def _log_path():
    from assistant import paths
    return paths.data_dir() / "wakeword.jsonl"


def _append(record):
    try:
        path = _log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        logger.debug("Could not record a wake-word event", exc_info=True)


def record_detection(score=0.0, model=""):
    """One time the engine decided it heard the wake word."""
    try:
        score = round(float(score), 3)
    except (TypeError, ValueError):
        score = 0.0
    _append({"event": "detected", "ts": time.time(), "score": score,
             "model": str(model or "")})


def record_outcome(heard):
    """What followed a detection: a command, or nothing.

    Nothing is the shape of a false accept. It is not proof - the person may
    have changed their mind - but a rate near 100% means the threshold or the
    model is wrong, and a rate near 0% means it is fine.
    """
    _append({"event": "outcome", "ts": time.time(), "heard": bool(heard)})


def read_events(path=None):
    """Every recorded event, oldest first. A bad line is skipped, not fatal."""
    path = path or _log_path()
    events = []
    try:
        handle = open(path, "r", encoding="utf-8", errors="replace")
    except OSError:
        return []
    with handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict) and record.get("event") in ("detected", "outcome"):
                events.append(record)
    return events


def summarize(events, window=OUTCOME_WINDOW_SECONDS):
    """Detections, real ones, false accepts, and the rate per hour.

    A detection is matched to the first outcome inside the window. A detection
    with no outcome at all counts as a false accept only once the window has
    passed, so a report run mid-listen does not blame the engine for a command
    that is still being spoken.
    """
    window = float(window or OUTCOME_WINDOW_SECONDS)
    ordered = sorted(events, key=lambda record: float(record.get("ts") or 0))
    detections = [record for record in ordered if record.get("event") == "detected"]
    outcomes = [record for record in ordered if record.get("event") == "outcome"]
    used = set()
    accepted = rejected = pending = 0
    for detection in detections:
        started = float(detection.get("ts") or 0)
        match = None
        for index, outcome in enumerate(outcomes):
            if index in used:
                continue
            when = float(outcome.get("ts") or 0)
            if started <= when <= started + window:
                match = index
                break
        if match is None:
            # Not matched: a command may still be coming, or the log ends here.
            pending += 1
            continue
        used.add(match)
        if outcomes[match].get("heard"):
            accepted += 1
        else:
            rejected += 1
    if detections:
        span = max(0.0, float(detections[-1].get("ts") or 0)
                   - float(detections[0].get("ts") or 0))
    else:
        span = 0.0
    resolved = accepted + rejected
    return {
        "detections": len(detections),
        "commands": accepted,
        "false_accepts": rejected,
        "unresolved": pending,
        "false_accept_rate": round(rejected / resolved, 3) if resolved else 0.0,
        "hours": round(span / 3600.0, 2),
        "per_hour": round(len(detections) / (span / 3600.0), 2) if span else 0.0,
        "mean_score": round(sum(float(record.get("score") or 0)
                                for record in detections)
                            / len(detections), 3) if detections else 0.0,
    }


def report(path=None, window=OUTCOME_WINDOW_SECONDS):
    return summarize(read_events(path), window=window)


def is_running():
    return _wakeword_thread is not None and _wakeword_thread.is_alive()


def ensure_started():
    """Start the worker for a callback registered earlier. True if running."""
    if is_running():
        return True
    if _wakeword_callback is None:
        return False
    start_wakeword_engine(_wakeword_callback)
    return True


def start_wakeword_engine(callback):
    global _wakeword_thread, _wakeword_active, _wakeword_callback
    with _wakeword_lock:
        _wakeword_callback = callback
        _wakeword_active = True
        if is_running():
            return
        _wakeword_stop.clear()
        _wakeword_thread = threading.Thread(
            target=_wakeword_worker,
            daemon=True,
            name="vave-wakeword",
        )
        from assistant.reliability import lifecycle

        try:
            lifecycle.start_thread("wakeword", _wakeword_thread, stop_wakeword_engine)
        except RuntimeError:
            # A worker is already registered (duplicate start): keep the
            # new callback, do not orphan this unstarted thread.
            _wakeword_thread = None

def pause_wakeword():
    global _wakeword_active
    _wakeword_active = False

def resume_wakeword():
    global _wakeword_active
    _wakeword_active = True


def stop_wakeword_engine():
    """Stop and join wake-word worker. Safe when it was never started."""
    global _wakeword_thread, _wakeword_active
    with _wakeword_lock:
        _wakeword_active = False
        _wakeword_stop.set()
        thread, _wakeword_thread = _wakeword_thread, None
    if (
        thread is not None
        and thread is not threading.current_thread()
        and thread.is_alive()
    ):
        thread.join(timeout=5)
    try:
        from assistant.reliability import lifecycle

        if thread is None or not thread.is_alive():
            lifecycle.unregister("wakeword", thread)
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)
