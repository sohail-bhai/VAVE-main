import logging
import threading
import time
logger = logging.getLogger(__name__)

import traceback

from assistant import call_context
from assistant.commands import execute_command
from assistant.config import get_int_setting, get_setting
from assistant.events import (
    EVENT_ASSISTANT_RESPONSE,
    EVENT_AUDIO_LEVEL,
    EVENT_ERROR,
    EVENT_RECOGNIZED_TEXT,
    EVENT_STATE_CHANGED,
    EVENT_STATUS,
    EventBus,
)
from assistant.speech import (
    listen, set_speech_enabled, set_speech_event_hooks, speak, voice_reply,
)
from assistant.state import AssistantState
from assistant.text_utils import normalize_command_text


class AssistantController:
    """
    Reusable assistant loop for the current CLI and a future GUI.

    The controller keeps blocking speech I/O in one place and emits queue-based
    events so a CustomTkinter UI can later poll without touching audio internals.
    """

    def __init__(self, event_bus=None, configure_speech_hooks=True,
                 speech_enabled=True, start_background_services=False,
                 *, start_wakeword=True):
        self.events = event_bus or EventBus()
        self.state = AssistantState.IDLE
        self._activity_state = AssistantState.IDLE
        self._state_lock = threading.RLock()
        self._speak_started_at = None
        self._speak_depth = 0
        self._running = False
        self._listening = False
        self._follow_until = 0.0
        self._task_lock = threading.Lock()
        self._active_task = None
        self._last_audio_emit_at = 0.0
        self._background_services_started = bool(start_background_services)

        # Both the caller and the saved preference must allow spoken output.
        set_speech_enabled(bool(speech_enabled) and bool(get_setting("speech_enabled", True)))

        if configure_speech_hooks:
            set_speech_event_hooks(
                response_callback=self._on_assistant_response,
                error_callback=self._on_speech_error,
                speech_started_callback=self._on_speech_started,
                speech_finished_callback=self._on_speech_finished,
                audio_level_callback=self._on_audio_level,
            )
            
        if self._background_services_started:
            # Register Graceful Interrupter Hotkey
            try:
                from assistant.interrupter import setup_interrupter
                setup_interrupter()
            except ImportError:
                pass

        # Register the callback even when this entry point leaves the mic off.
        # Only the continuous voice entry point may start hands-free at launch.
        try:
            from assistant.wakeword import (
                ensure_started, pause_wakeword, set_callback,
            )
            set_callback(self._on_wakeword_detected)
            if self._background_services_started and start_wakeword:
                if get_setting("wake_word_enabled", True):
                    ensure_started()
                else:
                    pause_wakeword()
        except ImportError:
            pass

        # Pre-import control plane modules on the main thread to prevent thread import race conditions
        try:
            import importlib
            for _mod in (
                "assistant.control.service",
                "assistant.control.secrets",
                "assistant.control.executor",
            ):
                importlib.import_module(_mod)
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

        if self._background_services_started:
            # Chat channels (SMS/WhatsApp/voice): command queue + reminders.
            try:
                from assistant.channels import start_workers
                start_workers()
            except ImportError:
                pass

            # Auto-resume interrupted control plane tasks
            if get_setting("auto_resume_tasks", True):
                self._start_task_auto_resume()

            try:
                from assistant import idle_unload
                idle_unload.start_idle_watcher()
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)

            if get_setting("clipboard_history_enabled", True):
                try:
                    from assistant.clipboard_history import ClipboardWatcher
                    self._clipboard_watcher = ClipboardWatcher()
                    self._clipboard_watcher.start()
                except Exception:
                    self._clipboard_watcher = None

    def _start_task_auto_resume(self):
        def _runner():
            try:
                from assistant.control.service import get_control_plane
                from assistant.control.executor import get_executor
                plane = get_control_plane()
                executor = get_executor(plane=plane)
                resumed = executor.resume_interrupted()
                if resumed:
                    logger.info(f"[VAVE] Automatically resumed {len(resumed)} interrupted task(s).")
            except Exception as e:
                logger.debug(f"[VAVE] Task auto-resume skipped: {e}")

        import threading
        threading.Thread(target=_runner, daemon=True, name="task-auto-resume").start()

    def _on_wakeword_detected(self):
        """Called by the background thread after an acoustic detection."""
        from assistant.speech import interrupt_speech
        from assistant.wakeword import pause_wakeword, record_outcome
        
        # Instantly silence any ongoing audio
        interrupt_speech()
        
        # Pause wake word so it doesn't conflict with main mic
        pause_wakeword()
        
        # Run one loop of listening. What it heard is recorded next to the
        # detection: a detection that produces no command is the shape of a
        # false accept, and that is the only way to measure the threshold.
        heard = []
        self._wake_outcome_hook = lambda command: heard.append(command)
        try:
            self.run_once()
        finally:
            self._wake_outcome_hook = None
            record_outcome(bool(heard))
        
        # Resume wake word engine after we're done, only if not explicitly disabled
        from assistant.config import get_setting
        if get_setting("wake_word_enabled", True):
            from assistant.wakeword import resume_wakeword
            resume_wakeword()

    def start(self, greet=True):
        self.run_forever(greet=greet)

    def run_forever(self, greet=True):
        if self._running:
            self.events.emit(EVENT_STATUS, "Assistant is already running.")
            return

        self._running = True
        self.set_state(AssistantState.IDLE)

        if greet:
            with voice_reply():
                self.greet()

        while self._running:
            from assistant.speech import output_pending
            if get_setting("microphone_muted", False) is True:
                self.events.emit(EVENT_STATUS, "Microphone muted")
                self._running = False
                break
            if output_pending():
                time.sleep(0.05)
                continue
            self.run_once()

        self.set_state(AssistantState.STOPPED)

    def handle_text_command(self, command_text, origin="voice"):
        """Run one typed command.

        `origin` is where it was typed. A dashboard command passes
        "desktop" so the confirmation goes to the in-app approval card
        instead of asking the microphone a question nobody spoke to.
        """
        from assistant import call_context

        token = call_context.set_origin(origin) if origin else None
        try:
            self.events.emit(EVENT_STATUS, "Processing text command.")
            try:
                # Phase 2E: the router is the root of one request's
                # orchestration tree; every nested orchestrator below
                # spends from the budget created here.
                with call_context.orchestration_scope("router"):
                    return self.process_command(command_text)
            except call_context.BudgetExceeded as error:
                logger.warning(
                    "Orchestration budget refused command: %s", error)
                return False
        finally:
            if token is not None:
                call_context.reset_origin(token)

    def stop(self):
        with self._task_lock:
            if self._active_task is not None:
                self._active_task.cancel()
        self._running = False
        state_lock = getattr(self, "_state_lock", None)
        if state_lock is not None:
            with state_lock:
                self._speak_depth = 0
                self._speak_started_at = None
        else:
            self._speak_depth = 0
            self._speak_started_at = None
        if self._background_services_started:
            try:
                from assistant.wakeword import stop_wakeword_engine

                stop_wakeword_engine()
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
            try:
                from assistant.channels import stop_workers

                stop_workers()
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
            try:
                from assistant import idle_unload

                idle_unload.stop_idle_watcher()
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
            watcher = getattr(self, "_clipboard_watcher", None)
            if watcher is not None:
                try:
                    watcher.stop()
                except Exception:
                    logger.debug("Best-effort step failed; continuing.", exc_info=True)
                self._clipboard_watcher = None
        self.set_state(AssistantState.STOPPED)

    def greet(self):
        user_name = get_setting("user_name", "Sir")
        assistant_name = get_setting("assistant_name")

        speak(f"Hi {user_name}, I'm {assistant_name}.")
        speak("How can I help you?")

    def run_once(self):
        import threading
        import time
        from assistant import call_context
        if not hasattr(self, 'audio_lock'):
            self.audio_lock = threading.Lock()
            
        if not self.audio_lock.acquire(blocking=False):
            return True

        try:
            if get_setting("microphone_muted", False) is True:
                self.events.emit(EVENT_STATUS, "Microphone muted")
                return True
            if self._listening:
                self.events.emit(EVENT_STATUS, "Listening is already in progress.")
                return True

            self._listening = True
            try:
                _stt_started = time.time()
                from assistant.identity import voice_request
                from assistant.speech import output_pending
                required = (get_setting("require_wake_phrase", False) is True
                            and not getattr(self, "_wake_outcome_hook", None))
                following = time.monotonic() < getattr(self, "_follow_until", 0)
                if required and not following:
                    self.events.emit(EVENT_STATUS, "Listening for Hey Alina or Alina")
                stop = getattr(self, "listen_stop", None)
                command = self._listen_for_command()
                if stop is not None and stop.is_set():
                    self.set_state(AssistantState.IDLE)
                    return True
                if command and not output_pending() and get_setting("microphone_muted", False) is not True:
                    command = voice_request(command, required, following)
                else:
                    command = ""
                # One STT sample per listen attempt: how long until text
                # arrived, or until the listen gave up as empty.
                try:
                    from assistant import latency
                    latency.record_stt(time.time() - _stt_started,
                                       got_text=bool(command))
                except Exception:
                    logger.debug("Best-effort step failed; continuing.", exc_info=True)
                if not command:
                    self.set_state(AssistantState.IDLE)
                    return True
                with voice_reply():
                    # Phase 2D: the voice loop is a trusted entry point and
                    # assigns the local interactive principal explicitly
                    # (previously inherited from call_context's "voice"
                    # default, which no longer exists). An origin already
                    # set by the caller is respected.
                    token = (call_context.set_origin("voice")
                             if not call_context.get_origin() else None)
                    try:
                        result = self.process_command(command)
                        if required:
                            duration = max(0, min(60, get_int_setting("follow_up_seconds", 8)))
                            self._follow_until = time.monotonic() + duration
                        return result
                    finally:
                        if token is not None:
                            call_context.reset_origin(token)
            finally:
                self._listening = False
        finally:
            self.audio_lock.release()

    def stop_current_task(self):
        with self._task_lock:
            task = self._active_task
            if task is not None:
                task.cancel()
        message = "Stopping current task." if task is not None else "No desktop task is running."
        self.events.emit(EVENT_STATUS, message, task_control=True)

    def process_command(self, command):
        from assistant.control.executor import CancelToken
        from assistant.file_summary import summary_source

        original = str(command or "").strip()
        command = normalize_command_text(original)
        if not command:
            self.set_state(AssistantState.IDLE)
            return True

        if command.rstrip(".!?") in {
            "stop this task",
            "stop current task",
            "cancel current task",
            "emergency stop",
            "abort task",
            "abort current task",
            "stop what you're doing",
            "stop what you are doing",
        }:
            self.stop_current_task()
            return True

        task = CancelToken()
        with self._task_lock:
            if self._active_task is not None:
                self.events.emit(EVENT_STATUS, "A desktop task is already running.", task_control=True)
                return True
            self._active_task = task

        # Set only while a wake-word detection is waiting for its outcome.
        hook = getattr(self, "_wake_outcome_hook", None)
        if hook is not None:
            try:
                hook(command)
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)

        self.events.emit(EVENT_RECOGNIZED_TEXT, command, text=command)
        self.set_state(AssistantState.PROCESSING)

        import time as _time
        _act_started = _time.time()

        try:
            with call_context.cancellation_scope(task):
                should_continue = execute_command(original if summary_source(original) else command)
        except call_context.Cancelled:
            from assistant import task_journal

            task_journal.record_task_attempt(
                request=command, origin=call_context.get_origin(), outcome="cancelled",
                reason="Stopped by the user.")
            self.events.emit(EVENT_STATUS, "Task stopped. Earlier actions are recorded in the activity log.",
                             task_control=True)
            should_continue = True
        except Exception as error:
            self.set_state(AssistantState.ERROR)
            self.events.emit(
                EVENT_ERROR,
                "Command processing failed.",
                error=str(error),
                command=command,
            )
            logger.info("Command processing error: %s", error)
            traceback.print_exc()
            snippet = str(command or "")[:50]
            if snippet:
                speak(f"Something went wrong with '{snippet}'.")
            else:
                speak("Something went wrong while processing that command.")
            should_continue = True
        finally:
            with self._task_lock:
                self._active_task = None

        if should_continue:
            self.set_state(AssistantState.IDLE)
        else:
            self.stop()

        try:
            from assistant import latency
            latency.record_act(_time.time() - _act_started, used_tools=None)
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

        return should_continue

    def set_state(self, state):
        if not isinstance(state, AssistantState):
            state = AssistantState(state)
        with self._state_lock:
            self._activity_state = state
            self._publish_state()

    def _publish_state(self):
        state = self._activity_state
        if (self._speak_depth > 0
                and state in (AssistantState.IDLE, AssistantState.PROCESSING)):
            state = AssistantState.SPEAKING
        previous_state = self.state

        if previous_state == state:
            return

        self.state = state
        self.events.emit(
            EVENT_STATE_CHANGED,
            state.value,
            previous_state=previous_state.value,
            state=state.value,
        )

    def _listen_for_command(self):
        timeout = get_int_setting("listen_timeout_seconds", 8)
        max_phrase_time = int(
            get_setting(
                "listen_phrase_time_limit_seconds",
                get_setting("normal_max_phrase_time", 25)
            )
        )
        pause_seconds = float(
            get_setting(
                "listen_pause_threshold_seconds",
                get_setting("normal_pause_seconds", 2.0)
            )
        )

        return listen(
            timeout=timeout,
            max_phrase_time=max_phrase_time,
            pause_seconds=pause_seconds,
            status_callback=self._on_listen_status,
            error_callback=self._on_speech_error,
        )

    def _on_listen_status(self, status):
        self.events.emit(EVENT_STATUS, status)
        lowered_status = status.lower()

        if "calibrating" in lowered_status:
            self.set_state(AssistantState.CALIBRATING)
        elif "listening" in lowered_status:
            self.set_state(AssistantState.LISTENING)
        elif "recognizing" in lowered_status:
            self.set_state(AssistantState.RECOGNIZING)
        elif "could not understand" in lowered_status:
            self.set_state(AssistantState.ERROR)
        elif "no speech" in lowered_status:
            self.set_state(AssistantState.IDLE)

    def _on_assistant_response(self, text):
        self.events.emit(EVENT_ASSISTANT_RESPONSE, text, text=text)

    def _on_speech_started(self, text):
        with self._state_lock:
            self._speak_depth += 1
            if self._speak_started_at is None:
                self._speak_started_at = time.monotonic()
            self._publish_state()

    def _on_speech_finished(self, text):
        self._on_audio_level(0.0)
        # One speak-stage latency sample; the doctor reads the percentiles.
        with self._state_lock:
            started = self._speak_started_at
            self._speak_depth = max(0, self._speak_depth - 1)
            final_finish = self._speak_depth == 0
            if final_finish:
                self._speak_started_at = None
            self._publish_state()
        if final_finish and started is not None:
            try:
                from assistant import latency
                latency.record_speak(time.monotonic() - started)
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _on_audio_level(self, level):
        try:
            clamped = min(1.0, max(0.0, float(level)))
        except (TypeError, ValueError):
            return
        now = time.monotonic()
        # Keep silence reset immediate while capping active meter bursts near 20 Hz.
        if clamped > 0.0 and (now - self._last_audio_emit_at) < 0.045:
            return
        self._last_audio_emit_at = now
        self.events.emit(EVENT_AUDIO_LEVEL, "", level=clamped)

    def _on_speech_error(self, message, error=None):
        payload = {"error": str(error)} if error is not None else {}
        self.events.emit(EVENT_ERROR, message, **payload)
