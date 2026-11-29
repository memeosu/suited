"""Runtime configuration, read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _csv(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


@dataclass(frozen=True)
class Settings:
    """All knobs for the app. ``Settings.from_env()`` reads the environment.

    ALLOWED_ORIGINS      comma separated CORS origins (default: http://localhost:3000)
    REDIS_URL            if set, use Redis as the cache backend (needs the ``redis`` package)
    CACHE_MAX_ENTRIES    in-memory LRU capacity (default 2048)
    CACHE_TTL_S          cache entry lifetime in seconds (default 3600)
    REQUEST_TIMEOUT_S    per-request compute timeout; exceeded -> HTTP 503 (default 60)
    RATE_LIMIT_PER_MIN   sustained requests/minute per client IP; 0 disables (default 120)
    RATE_LIMIT_BURST     token bucket capacity (default 40)
    TRUST_PROXY          "1": use the first X-Forwarded-For hop as the client IP
    DATABASE_URL         game storage (default: a local SQLite file; use Postgres in production)
    TELEGRAM_BOT_TOKEN   bot token that signs Telegram Mini App data; without it Telegram
                         sign-in is off (503). A secret: set it only in the host's dashboard
    TABLE_TURN_SECONDS   time a player has to act at a private table before being checked or
                         folded (default 30)
    TABLE_NEXT_HAND_SECONDS  pause before a private table deals its next hand (default 5)
    TABLE_AWAY_SECONDS   a player not seen at a table for this long sits out (default 90)
    """

    allowed_origins: list[str] = field(default_factory=lambda: ["http://localhost:3000"])
    redis_url: str | None = None
    cache_max_entries: int = 2048
    cache_ttl_s: float = 3600.0
    request_timeout_s: float = 60.0
    rate_limit_per_min: float = 120.0
    rate_limit_burst: int = 40
    trust_proxy: bool = False
    database_url: str = "sqlite:///./poker.db"
    telegram_bot_token: str | None = field(default=None, repr=False)  # a secret: never print it
    table_turn_seconds: float = 30.0
    table_next_hand_seconds: float = 5.0
    table_away_seconds: float = 90.0

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        e = os.environ if env is None else env
        return cls(
            allowed_origins=_csv(e.get("ALLOWED_ORIGINS", "http://localhost:3000")),
            redis_url=e.get("REDIS_URL") or None,
            cache_max_entries=int(e.get("CACHE_MAX_ENTRIES", 2048)),
            cache_ttl_s=float(e.get("CACHE_TTL_S", 3600)),
            request_timeout_s=float(e.get("REQUEST_TIMEOUT_S", 60)),
            rate_limit_per_min=float(e.get("RATE_LIMIT_PER_MIN", 120)),
            rate_limit_burst=int(e.get("RATE_LIMIT_BURST", 40)),
            trust_proxy=e.get("TRUST_PROXY", "0") in ("1", "true", "True"),
            database_url=e.get("DATABASE_URL") or "sqlite:///./poker.db",
            telegram_bot_token=e.get("TELEGRAM_BOT_TOKEN") or None,
            table_turn_seconds=float(e.get("TABLE_TURN_SECONDS", 30)),
            table_next_hand_seconds=float(e.get("TABLE_NEXT_HAND_SECONDS", 5)),
            table_away_seconds=float(e.get("TABLE_AWAY_SECONDS", 90)),
        )
