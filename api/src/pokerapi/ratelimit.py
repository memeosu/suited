"""In-memory per-key token bucket."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from starlette.requests import Request


class TokenBucketLimiter:
    """``per_minute`` sustained rate, ``burst`` capacity. ``per_minute <= 0`` disables it."""

    def __init__(
        self, per_minute: float, burst: int, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.rate = per_minute / 60.0
        self.burst = max(1, burst)
        self._clock = clock
        self._buckets: dict[str, tuple[float, float]] = {}  # key -> (tokens, last_ts)
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self.rate > 0

    def allow(self, key: str) -> tuple[bool, float]:
        """Return (allowed, seconds until a token is available)."""
        now = self._clock()
        with self._lock:
            tokens, last = self._buckets.get(key, (float(self.burst), now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            if tokens >= 1.0:
                self._buckets[key] = (tokens - 1.0, now)
                ok, wait = True, 0.0
            else:
                self._buckets[key] = (tokens, now)
                ok, wait = False, (1.0 - tokens) / self.rate
            if len(self._buckets) > 10_000:  # drop idle, fully refilled buckets
                full = [
                    k
                    for k, (t, ts) in self._buckets.items()
                    if t + (now - ts) * self.rate >= self.burst
                ]
                for k in full:
                    del self._buckets[k]
            return ok, wait


def client_ip(request: Request, trust_proxy: bool) -> str:
    """The caller's IP: the first X-Forwarded-For hop when behind a trusted proxy."""
    ip = request.client.host if request.client else "unknown"
    if trust_proxy:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            ip = fwd.split(",")[0].strip()
    return ip
