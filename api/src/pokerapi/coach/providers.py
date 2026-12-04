"""Which model answers a coach question: the primary provider, or a fallback if the primary fails.

A provider that fails with a credit or key error (401, 402, 403) is skipped for a cooldown, since
those do not clear in seconds. Rate limits, server errors and network errors fall back for this
question only. A bad request (400) is our bug, so it is not hidden by a fallback.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import openai

from .llm import ChatClient
from .pricing import is_peak

# Statuses that mean the primary cannot answer until someone fixes its credit or key.
_COOLDOWN_STATUSES = (401, 402, 403)
# Statuses that mean a provider cannot answer this question, but may answer the next one.
_FALL_BACK_STATUSES = (401, 402, 403, 429)


@dataclass
class Provider:
    name: str  # "primary" or "fallback"; written to the log
    client: ChatClient
    model: str
    thinking: bool
    effort: str | None  # None when thinking is off
    free: bool  # True: answers from this provider cost nothing in the spend ledger


class ProviderChain:
    """The providers to try, in order, with the primary's cooldown state.

    ``primary`` may be None (no primary key), and ``fallback`` may be None (no fallback key).

    At DeepSeek's peak hours, with ``prefer_fallback_at_peak``, the fallback is asked first and
    the primary only if the fallback fails. ``now`` gives the current time, for that check.
    """

    def __init__(
        self,
        primary: Provider | None,
        fallback: Provider | None,
        cooldown_seconds: float,
        clock: Callable[[], float] = time.monotonic,
        *,
        prefer_fallback_at_peak: bool = False,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.primary = primary
        self.fallback = fallback
        self._cooldown_seconds = cooldown_seconds
        self._clock = clock
        self._cooldown_until: float | None = None
        self._lock = threading.Lock()
        self._prefer_fallback_at_peak = prefer_fallback_at_peak
        self._now = now

    def has_provider(self) -> bool:
        return self.primary is not None or self.fallback is not None

    def set_primary(self, primary: Provider | None) -> None:
        with self._lock:
            self.primary = primary

    def order(self) -> list[Provider]:
        """The providers to try for the next question. Empty only when there is none."""
        if self.primary is None:
            return [self.fallback] if self.fallback is not None else []
        if self.fallback is None:
            return [self.primary]
        with self._lock:
            cooling = self._cooldown_until is not None and self._clock() < self._cooldown_until
        if cooling:
            return [self.fallback]
        if self._prefer_fallback_at_peak and is_peak(self._now()):
            return [self.fallback, self.primary]
        return [self.primary, self.fallback]

    def should_fall_back(self, exc: openai.APIError) -> bool:
        """True when the next provider should answer after this error. Timeouts count as
        connection errors."""
        if isinstance(exc, openai.APIConnectionError):
            return True
        if isinstance(exc, openai.APIStatusError):
            return exc.status_code in _FALL_BACK_STATUSES or exc.status_code >= 500
        return False

    def record_failure(self, provider: Provider, exc: openai.APIError) -> None:
        """Start the primary's cooldown after a credit or key error. Other failures do not."""
        if provider is not self.primary:
            return
        if isinstance(exc, openai.APIStatusError) and exc.status_code in _COOLDOWN_STATUSES:
            with self._lock:
                self._cooldown_until = self._clock() + self._cooldown_seconds
