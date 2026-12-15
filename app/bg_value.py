"""A value computed off the request path and served from memory.

Pages never wait on a slow aggregate: they read the last good value, and a
stale value starts one background refresh. On a refresh error the last good
value stays (a count is never replaced by a blank). A cold process waits at
most `first_wait` seconds for the first computation.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Optional

log = logging.getLogger(__name__)


class BackgroundValue:
    def __init__(self, compute: Callable[[], Any], ttl: float, err_ttl: float = 30.0,
                 first_wait: float = 1.5, name: str = "bg_value"):
        self._compute = compute
        self.ttl, self.err_ttl, self.first_wait, self.name = ttl, err_ttl, first_wait, name
        self._lock = threading.Lock()
        self._value: Any = None
        self._have = False
        self._fresh_at = 0.0        # last success
        self._tried_at = 0.0        # last attempt (success or failure)
        self._thread: Optional[threading.Thread] = None

    def _run(self) -> None:
        try:
            v = self._compute()
            with self._lock:
                self._value, self._have, self._fresh_at = v, True, time.monotonic()
        except Exception:  # noqa: BLE001 -- keep the last good value
            log.info("%s refresh failed; serving last good value", self.name, exc_info=True)
        finally:
            with self._lock:
                self._tried_at = time.monotonic()
                self._thread = None

    def _due(self, now: float) -> bool:
        if self._thread is not None:
            return False
        if self._have and now - self._fresh_at < self.ttl:
            return False
        return now - self._tried_at >= (self.err_ttl if self._tried_at > self._fresh_at else 0)

    def get(self) -> Any:
        now = time.monotonic()
        with self._lock:
            start = self._due(now)
            if start:
                self._thread = threading.Thread(target=self._run, name=self.name, daemon=True)
                self._thread.start()
            t, have = self._thread, self._have
        if not have and t is not None and self.first_wait > 0:
            t.join(self.first_wait)
        with self._lock:
            return self._value

    def reset(self) -> None:
        with self._lock:
            self._value, self._have, self._fresh_at, self._tried_at = None, False, 0.0, 0.0
