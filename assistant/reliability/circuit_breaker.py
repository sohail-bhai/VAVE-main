"""Small thread-safe circuit breaker for repeatedly failing subsystems."""

from __future__ import annotations

import threading
import time
from enum import Enum


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitOpen(RuntimeError):
    pass


class CircuitBreaker:
    def __init__(self, failure_threshold=3, recovery_seconds=300, clock=None):
        self.failure_threshold = max(1, int(failure_threshold))
        self.recovery_seconds = max(0.0, float(recovery_seconds))
        self._clock = clock or time.monotonic
        self._failures = 0
        self._opened_at = None
        self._half_open_in_flight = False
        self._state = CircuitState.CLOSED
        self._lock = threading.Lock()

    def _maybe_transition_unlocked(self):
        if (
            self._state == CircuitState.OPEN
            and self._opened_at is not None
            and self._clock() - self._opened_at >= self.recovery_seconds
        ):
            self._state = CircuitState.HALF_OPEN
            self._half_open_in_flight = False

    @property
    def state(self):
        with self._lock:
            self._maybe_transition_unlocked()
            return self._state

    @property
    def failures(self):
        with self._lock:
            return self._failures

    def allow(self):
        with self._lock:
            self._maybe_transition_unlocked()
            if self._state == CircuitState.CLOSED:
                return True
            if self._state == CircuitState.HALF_OPEN:
                # Single-flight recovery probe prevents concurrent stampedes.
                if self._half_open_in_flight:
                    return False
                self._half_open_in_flight = True
                return True
            return False

    def release_probe(self):
        """Release an unused HALF_OPEN probe slot (e.g. cancelled before completion)."""
        with self._lock:
            if self._state == CircuitState.HALF_OPEN:
                self._half_open_in_flight = False

    def record_success(self):
        with self._lock:
            self._failures = 0
            self._opened_at = None
            self._half_open_in_flight = False
            self._state = CircuitState.CLOSED

    def record_failure(self):
        with self._lock:
            self._failures += 1
            if self._state == CircuitState.HALF_OPEN or self._failures >= self.failure_threshold:
                self._state = CircuitState.OPEN
                self._opened_at = self._clock()
                self._half_open_in_flight = False

    def trip(self):
        """Open immediately for a known permanent or expensive failure."""
        with self._lock:
            self._failures = max(self._failures, self.failure_threshold)
            self._state = CircuitState.OPEN
            self._opened_at = self._clock()
            self._half_open_in_flight = False

    def call(self, function, *args, **kwargs):
        with self._lock:
            self._maybe_transition_unlocked()
            if self._state == CircuitState.OPEN:
                raise CircuitOpen("circuit is open; retry suppressed")
            is_probe = False
            if self._state == CircuitState.HALF_OPEN:
                if self._half_open_in_flight:
                    raise CircuitOpen("circuit recovery probe already in flight")
                self._half_open_in_flight = True
                is_probe = True
        completed = False
        try:
            result = function(*args, **kwargs)
            completed = True
        except Exception:
            completed = True
            self.record_failure()
            raise
        finally:
            if is_probe and not completed:
                self.release_probe()
        self.record_success()
        return result

    def snapshot(self):
        with self._lock:
            self._maybe_transition_unlocked()
            return {
                "state": self._state.value,
                "failures": self._failures,
                "failure_threshold": self.failure_threshold,
                "recovery_seconds": self.recovery_seconds,
                "half_open_in_flight": self._half_open_in_flight,
            }
