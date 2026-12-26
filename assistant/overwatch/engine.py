import time
from contextlib import nullcontext
import threading
from assistant.reliability import lifecycle
try:
    import uiautomation as auto
except (ImportError, Exception):
    auto = None
import logging

from assistant.config import get_setting
from assistant import events
from assistant.overwatch.rules import OverwatchRule
from assistant.overwatch.limits import RateLimiter
from assistant.overwatch.scanner import scan_windows

logger = logging.getLogger(__name__)

# How long stop() waits for the scan thread to finish one pass and leave.
JOIN_TIMEOUT = 5.0
MIN_SCAN_INTERVAL = 0.25
CLICK_DEDUP_SECONDS = 5.0
CANDIDATE_DEDUP_SECONDS = 5.0
DENIAL_COOLDOWN_SECONDS = 30.0
MAX_TRACKED_IDS = 512
MAX_ERROR_BACKOFF = 30.0


class OverwatchEngine:
    def __init__(self):
        self._active = False
        self._paused = False
        self._owner_stopped = False
        self._generation = 0
        self._thread = None
        self._state_lock = threading.RLock()
        self._stop_event = threading.Event()
        self._bus = None
        self.rules = []
        self.limiter = RateLimiter(max_actions=5, interval=10.0)
        self._recent_clicks = {}
        self._recent_candidates = {}
        self._recent_denials = {}
        self._consecutive_errors = 0
        self.stats = {
            "scans": 0,
            "candidates_emitted": 0,
            "clicks_attempted": 0,
            "clicks_succeeded": 0,
            "clicks_denied": 0,
            "stale_worker_drops": 0,
            "errors": 0,
            "last_error": "",
        }

    def configure(self, bus: events.EventBus):
        self._bus = bus
        self._reload_rules()

    def _reload_rules(self):
        config = get_setting("overwatch", {}) or {}
        if not isinstance(config, dict):
            config = {}
        new_rules = []
        for r in (config.get("rules", []) or []):
            if not isinstance(r, dict):
                continue
            target = str(r.get("target_text", "") or "").strip()
            if not target:
                continue
            new_rules.append(OverwatchRule(
                target_text=target,
                auto_click=bool(r.get("auto_click", False)),
                require_focus=bool(r.get("require_focus", False)),
                pattern=str(r.get("pattern", "exact") or "exact"),
            ))
        with self._state_lock:
            self.rules = new_rules

    def status(self) -> dict:
        with self._state_lock:
            alive = bool(self._thread and self._thread.is_alive())
            return {
                "active": bool(self._active),
                "paused": bool(self._paused),
                "running": alive,
                "generation": int(self._generation),
                "owner_stopped": bool(self._owner_stopped),
                "rule_count": len(self.rules),
                "tracked_clicks": len(self._recent_clicks),
                "tracked_candidates": len(self._recent_candidates),
                "tracked_denials": len(self._recent_denials),
                "stats": dict(self.stats),
            }

    @lifecycle.serialized
    def start(self) -> bool:
        with self._state_lock:
            if self._active or (self._thread and self._thread.is_alive()):
                return False
            self._generation += 1
            gen = self._generation
            self._active = True
            self._paused = False
            self._owner_stopped = False
            self._consecutive_errors = 0
            self._stop_event = threading.Event()
            stop_evt = self._stop_event
            self._reload_rules()
            thread = threading.Thread(
                target=self._run_loop,
                args=(gen, stop_evt),
                daemon=True,
                name=f"OverwatchEngine-g{gen}",
            )
            self._thread = thread
        try:
            lifecycle.start_thread("overwatch", thread, self.stop)
        except BaseException:
            with self._state_lock:
                if self._generation == gen:
                    self._active = False
                    self._thread = None
            raise
        if self._bus:
            self._bus.emit(events.EVENT_OVERWATCH_STATE, "Overwatch activated.")
        return True

    def pause(self) -> bool:
        with self._state_lock:
            if not self._active or self._paused:
                return False
            self._paused = True
        if self._bus:
            self._bus.emit(events.EVENT_OVERWATCH_STATE, "Overwatch paused.")
        return True

    def resume(self) -> bool:
        with self._state_lock:
            if not self._active or not self._paused or self._owner_stopped:
                return False
            self._paused = False
        if self._bus:
            self._bus.emit(events.EVENT_OVERWATCH_STATE, "Overwatch resumed.")
        return True

    def stop(self) -> bool:
        """Ask the scan loop to leave, invalidate its generation, and wait."""
        with self._state_lock:
            was_running = bool(self._active or (self._thread and self._thread.is_alive()))
            self._generation += 1
            self._active = False
            self._paused = False
            self._owner_stopped = True
            self._stop_event.set()
            thread = self._thread
        if thread is not None and thread.is_alive():
            if thread is threading.current_thread():
                # stop() from inside the loop would deadlock on its own join.
                return False
            thread.join(timeout=JOIN_TIMEOUT)
            if thread.is_alive():
                logger.warning("Overwatch thread did not stop within %.1fs",
                               JOIN_TIMEOUT)
                return False
        if thread is None or not thread.is_alive():
            lifecycle.unregister("overwatch", thread)
            with self._state_lock:
                if self._thread is thread:
                    self._thread = None
        if was_running and self._bus:
            self._bus.emit(events.EVENT_OVERWATCH_STATE, "Overwatch stopped.")
        return True

    def _prune_dedup_maps(self, now: float) -> None:
        cutoff_click = now - max(CLICK_DEDUP_SECONDS * 2, 10.0)
        cutoff_cand = now - max(CANDIDATE_DEDUP_SECONDS * 2, 10.0)
        cutoff_deny = now - max(DENIAL_COOLDOWN_SECONDS * 2, 60.0)
        with self._state_lock:
            self._recent_clicks = {
                k: v for k, v in self._recent_clicks.items() if v >= cutoff_click
            }
            self._recent_candidates = {
                k: v for k, v in self._recent_candidates.items() if v >= cutoff_cand
            }
            self._recent_denials = {
                k: v for k, v in self._recent_denials.items() if v >= cutoff_deny
            }
            for attr in ("_recent_clicks", "_recent_candidates", "_recent_denials"):
                mapping = getattr(self, attr)
                if len(mapping) > MAX_TRACKED_IDS:
                    trimmed = dict(sorted(mapping.items(), key=lambda kv: kv[1])[-MAX_TRACKED_IDS:])
                    setattr(self, attr, trimmed)

    def _scan_interval(self) -> float:
        cfg = get_setting("overwatch", {}) or {}
        try:
            raw = float(cfg.get("scan_interval", 1.0))
        except (TypeError, ValueError):
            raw = 1.0
        return max(MIN_SCAN_INTERVAL, min(60.0, raw))

    def _session_valid(self, generation: int | None, stop_evt: threading.Event | None = None) -> bool:
        evt = stop_evt if stop_evt is not None else self._stop_event
        with self._state_lock:
            if not self._active or self._paused or self._owner_stopped or evt.is_set():
                return False
            if generation is not None and generation != self._generation:
                return False
            return True

    def _run_loop(self, generation: int | None = None, stop_evt: threading.Event | None = None):
        if generation is None:
            with self._state_lock:
                generation = self._generation
        if stop_evt is None:
            stop_evt = self._stop_event
        # Keep COM initialized for the whole worker lifetime, including cleanup
        # when the scan or its shutdown path raises.
        context = auto.UIAutomationInitializerInThread() if auto else nullcontext()
        with context:
            while not stop_evt.is_set():
                with self._state_lock:
                    if not self._active or generation != self._generation:
                        break
                    paused = self._paused
                interval = self._scan_interval()
                if paused:
                    stop_evt.wait(interval)
                    continue
                try:
                    cfg = get_setting("overwatch", {}) or {}
                    max_z = max(1, int(cfg.get("max_z_order", 3) or 3))
                    elements = scan_windows(max_z_order=max_z)
                    with self._state_lock:
                        if not self._active or self._paused or generation != self._generation or stop_evt.is_set():
                            self.stats["stale_worker_drops"] += 1
                            continue
                        self.stats["scans"] += 1
                        rules_snapshot = list(self.rules)
                    self._prune_dedup_maps(time.monotonic())
                    self._consecutive_errors = 0

                    for el in elements:
                        if not self._session_valid(generation, stop_evt):
                            with self._state_lock:
                                self.stats["stale_worker_drops"] += 1
                            break
                        for rule in rules_snapshot:
                            if not self._session_valid(generation, stop_evt):
                                break
                            if rule.matches(el.get("name", "")):
                                self._handle_match(el, rule, generation=generation, stop_evt=stop_evt)
                except Exception as e:
                    if generation != self._generation or stop_evt.is_set():
                        break
                    self._consecutive_errors += 1
                    with self._state_lock:
                        self.stats["errors"] += 1
                        self.stats["last_error"] = str(e)[:200]
                    logger.error("Overwatch engine error: %s", e)
                    interval = min(
                        MAX_ERROR_BACKOFF,
                        interval * (2 ** min(self._consecutive_errors, 4)),
                    )

                # Event, not sleep: stop() wakes this immediately instead of
                # waiting out a scan interval, and shutdown is not a sleep away.
                stop_evt.wait(interval)

    def _handle_match(self, element, rule, *, generation: int | None = None, stop_evt: threading.Event | None = None):
        if not self._session_valid(generation, stop_evt):
            if generation is not None:
                with self._state_lock:
                    self.stats["stale_worker_drops"] += 1
            return
        raw_rid = element.get("runtime_id")
        if raw_rid is None:
            return
        rid = tuple(raw_rid)
        now = time.monotonic()

        with self._state_lock:
            last_click = self._recent_clicks.get(rid)
            if last_click is not None and (now - last_click) < CLICK_DEDUP_SECONDS:
                return
            last_deny = self._recent_denials.get(rid)
            if last_deny is not None and (now - last_deny) < DENIAL_COOLDOWN_SECONDS:
                return
            last_cand = self._recent_candidates.get(rid)
            should_emit_candidate = (last_cand is None) or ((now - last_cand) >= CANDIDATE_DEDUP_SECONDS)
            if should_emit_candidate:
                self._recent_candidates[rid] = now
                self.stats["candidates_emitted"] += 1

        if should_emit_candidate and self._bus:
            self._bus.emit(
                events.EVENT_OVERWATCH_CANDIDATE,
                f"Found candidate: {element.get('name', '')}",
                name=element.get("name", ""),
            )

        if not rule.auto_click:
            return

        if not self.limiter.allow():
            logger.warning("Overwatch rate limit exceeded. Ignoring match.")
            return

        from assistant import guard
        if guard.is_killed():
            logger.warning("Overwatch auto-click blocked: kill switch active.")
            return

        ctrl = element.get("control")
        if ctrl is None:
            return
        if getattr(ctrl, "IsOffscreen", False) is True or getattr(ctrl, "IsEnabled", True) is False:
            logger.debug("Skipping offscreen/disabled Overwatch target '%s'.", element.get("name", ""))
            return

        def _do_click():
            from assistant import call_context
            call_context.check_cancelled()
            if not self._session_valid(generation, stop_evt):
                raise call_context.Cancelled("Overwatch session stopped or superseded before click.")
            if guard.is_killed():
                raise guard.ToolDenied("Kill switch active.")
            if getattr(ctrl, "IsOffscreen", False) is True or getattr(ctrl, "IsEnabled", True) is False:
                raise RuntimeError("Target control is no longer visible or enabled.")
            if rule.require_focus:
                ctrl.SetFocus()
                call_context.check_cancelled()
                if not self._session_valid(generation, stop_evt):
                    raise call_context.Cancelled("Overwatch session stopped or superseded before click.")
            ctrl.Click(waitTime=0.1)

        # Phase 2D (F-03): run under the explicit "overwatch" origin
        # (its scoped safety block), never the ambient voice default
        # this thread used to inherit.
        from assistant import call_context
        token = call_context.set_origin("overwatch")
        # Record dispatch timestamp BEFORE invoking click so a timeout or
        # post-dispatch exception never triggers a duplicate click on the next poll.
        with self._state_lock:
            self._recent_clicks[rid] = now
            self.stats["clicks_attempted"] += 1
        try:
            try:
                guard.call(_do_click, _tool_name="overwatch_auto_click")
            finally:
                call_context.reset_origin(token)
            with self._state_lock:
                self.stats["clicks_succeeded"] += 1
            logger.info("Overwatch auto-clicked: %s", element.get("name", ""))

            if self._bus:
                self._bus.emit(events.EVENT_OVERWATCH_ACTION, f"Auto-clicked: {element.get('name', '')}")

        except guard.ToolDenied as e:
            # Keep a denial cooldown so repeated polls do not trigger approval
            # or notification storms for the same element.
            with self._state_lock:
                self._recent_denials[rid] = now
                self.stats["clicks_denied"] += 1
            logger.warning("Overwatch auto-click denied by guard: %s", e)
        except call_context.Cancelled:
            logger.info("Overwatch auto-click cancelled before execution for '%s'.", element.get("name", ""))
        except Exception as e:
            with self._state_lock:
                self.stats["errors"] += 1
                self.stats["last_error"] = str(e)[:200]
            logger.error("Failed to click element %s: %s", element.get("name", ""), e)


_engine = OverwatchEngine()


def configure(event_bus: events.EventBus):
    _engine.configure(event_bus)


def is_available():
    """Overwatch drives the Windows UI Automation API, which has no equivalent here."""
    try:
        import uiautomation  # noqa: F401
        return True
    except ImportError:
        return False


def start_overwatch(rules: list = None):
    if not is_available():
        return "Overwatch is not available on this computer. It needs Windows UI Automation."

    if rules is not None:
        if not isinstance(rules, list):
            return "Failed: Overwatch rules must be a list."
        current = get_setting("overwatch", {}) or {}
        updated = dict(current) if isinstance(current, dict) else {}
        updated["rules"] = [dict(r) for r in rules if isinstance(r, dict)]
        from assistant.config import update_setting
        update_setting("overwatch", updated)
        _engine._reload_rules()

    started = _engine.start()
    return "Overwatch started." if started else "Overwatch is already running."


def stop_overwatch():
    stopped = _engine.stop()
    if not stopped:
        return "Failed: Overwatch worker did not stop cleanly within timeout."
    return "Overwatch stopped."
