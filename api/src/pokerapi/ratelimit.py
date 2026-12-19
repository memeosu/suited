"""In-memory per-key token bucket."""

from __future__ import annotations

import hashlib
import math
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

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


class InFlight:
    """How many requests each key has running right now, capped at ``limit`` per key.
    ``limit <= 0`` disables the cap."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self._counts: dict[str, int] = {}
        self._lock = threading.Lock()

    def acquire(self, key: str) -> bool:
        if self.limit <= 0:
            return True
        with self._lock:
            count = self._counts.get(key, 0)
            if count >= self.limit:
                return False
            self._counts[key] = count + 1
            return True

    def release(self, key: str) -> None:
        if self.limit <= 0:
            return
        with self._lock:
            count = self._counts.get(key, 0) - 1
            if count > 0:
                self._counts[key] = count
            else:
                self._counts.pop(key, None)

    def running(self, key: str) -> int:
        with self._lock:
            return self._counts.get(key, 0)


def client_ip(request: Request, trust_proxy: bool, hops: int = 1, header: str = "") -> str:
    """The caller's IP, for rate limits and quotas.

    A client can write any X-Forwarded-For value it likes, but the proxy in front of the app
    appends the address it saw at the end. So behind a proxy the entry ``hops`` places from the
    right is the one to trust, and the left-most entries are ignored. ``header`` (for example
    ``cf-connecting-ip``) is used instead when the proxy sets it.
    """
    if header:
        value = request.headers.get(header, "").strip()
        if value:
            return value
    if trust_proxy:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            parts = [p.strip() for p in fwd.split(",") if p.strip()]
            if parts:
                return parts[-hops] if len(parts) >= hops else parts[0]
    return request.client.host if request.client else "unknown"


def ip_hash(ip: str) -> str:
    """The form of an address that is stored: a salted SHA-256, never the address itself."""
    return hashlib.sha256(("pokerapi-ip:" + ip).encode()).hexdigest()


def utc_midnight(now: datetime) -> datetime:
    """The start of the UTC day that ``now`` falls in. Daily quotas reset here."""
    return now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def seconds_to_utc_midnight(now: datetime) -> int:
    """Whole seconds until the next UTC midnight, at least 1: the Retry-After for a daily quota."""
    next_midnight = utc_midnight(now) + timedelta(days=1)
    return max(1, math.ceil((next_midnight - now.astimezone(UTC)).total_seconds()))
