import logging
logger = logging.getLogger(__name__)

import threading
import pyaudio
import numpy as np
import time

# The one model every openwakeword build ships. Used when a configured
# bundled name is missing from this build.
FALLBACK_WAKE_WORD = "hey_jarvis"

_wakeword_thread = None
_wakeword_active = False
_wakeword_callback = None
_wakeword_stop = threading.Event()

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
    global _wakeword_active
    try:
        # The model is loaded on the first active pass, not at thread start.
        # openwakeword pulls in scikit-learn (about 1.5s of CPU), and a paused
        # engine - which is what the dashboard starts with until the user turns
        # hands-free on - must cost nothing at startup.
        owwModel = None
        threshold = 0.6
        audio = None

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
            if not _wakeword_active:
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
                audio = pyaudio.PyAudio()

            mic_stream = None
            try:
                mic_stream = audio.open(format=FORMAT, channels=CHANNELS, rate=RATE, input=True, frames_per_buffer=CHUNK)
                breaker.record_success()
                logger.info("[VAVE] Wake word listening started.")

                while _wakeword_active and not _wakeword_stop.is_set():
                    data = np.frombuffer(mic_stream.read(CHUNK, exception_on_overflow=False), dtype=np.int16)
                    prediction = owwModel.predict(data)

                    # Only one model is loaded, so the top score is that model's.
                    score = max(prediction.values()) if prediction else 0.0
                    if score > threshold:
                        logger.info(f"\n[VAVE] Wake word detected! (Score: {score})")
                        if _wakeword_callback:
                            # We MUST close stream before callback so the main microphone can be used by speech_recognition
                            mic_stream.stop_stream()
                            mic_stream.close()
                            mic_stream = None

                            _wakeword_callback()

                        # Wait a bit after callback completes
                        time.sleep(1)
                        break

                # If _wakeword_active became false during the inner loop
            except Exception as e:
                breaker.record_failure()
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
                        pass

    except ImportError:
        logger.info("[VAVE] openwakeword not installed. Hands-free mode disabled.")
    except Exception as e:
        logger.info(f"[VAVE] Failed to start wake word engine: {e}")
    finally:
        if audio is not None:
            try:
                audio.terminate()
            except Exception:
                pass

def set_callback(callback):
    """Remember what to call on detection without starting the engine."""
    global _wakeword_callback
    _wakeword_callback = callback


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
    _wakeword_callback = callback
    _wakeword_active = True
    _wakeword_stop.clear()
    
    if not is_running():
        _wakeword_thread = threading.Thread(
            target=_wakeword_worker,
            daemon=True,
            name="vave-wakeword",
        )
        _wakeword_thread.start()
        try:
            from assistant.reliability import lifecycle

            lifecycle.register_thread("wakeword", _wakeword_thread, stop_wakeword_engine)
        except Exception:
            pass

def pause_wakeword():
    global _wakeword_active
    _wakeword_active = False

def resume_wakeword():
    global _wakeword_active
    _wakeword_active = True


def stop_wakeword_engine():
    """Stop and join wake-word worker. Safe when it was never started."""
    global _wakeword_thread, _wakeword_active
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

        lifecycle.unregister("wakeword")
    except Exception:
        pass
