"""Runtime configuration, read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _csv(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


def _max_rounds(value: str) -> int:
    rounds = int(value)
    if rounds < 1:
        raise ValueError("COACH_MAX_ROUNDS must be at least 1")
    return rounds


def _flag(value: str, name: str) -> bool:
    # Strict on purpose: a typo should fail at start-up, not silently switch thinking off.
    v = value.strip().lower()
    if v in ("1", "true"):
        return True
    if v in ("0", "false"):
        return False
    raise ValueError(f"{name} must be 1 or 0, got {value!r}")


def _effort(value: str) -> str:
    v = value.strip().lower()
    if v not in ("low", "high", "max"):
        raise ValueError(f"COACH_EFFORT must be low, high or max, got {value!r}")
    return v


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
    COACH_API_KEY        key for the hand coach's model API; falls back to DEEPSEEK_API_KEY.
                         Without a key the coach answers 503. A secret: never printed
    COACH_BASE_URL       OpenAI-compatible API base URL (default https://api.deepseek.com)
    COACH_MODEL          model name (default deepseek-flash; also deepseek-v4-pro)
    COACH_MAX_ROUNDS     model calls per question before the coach gives up (default 6)
    COACH_RATE_PER_MIN   coach questions per minute per client IP; 0 disables (default 6)
    COACH_RATE_BURST     coach questions allowed at once before that rate applies (default 3)
    COACH_THINKING       "1" or "0": the model's thinking mode (default 1)
    COACH_EFFORT         thinking effort: low, high or max (default high)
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
    coach_api_key: str | None = field(default=None, repr=False)  # a secret: never print it
    coach_base_url: str = "https://api.deepseek.com"
    coach_model: str = "deepseek-flash"
    coach_max_rounds: int = 6
    coach_thinking: bool = True
    coach_effort: str = "high"
    coach_rate_per_min: float = 6.0
    coach_rate_burst: int = 3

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
            coach_api_key=e.get("COACH_API_KEY") or e.get("DEEPSEEK_API_KEY") or None,
            coach_base_url=e.get("COACH_BASE_URL") or "https://api.deepseek.com",
            coach_model=e.get("COACH_MODEL") or "deepseek-flash",
            coach_max_rounds=_max_rounds(e.get("COACH_MAX_ROUNDS", "6")),
            coach_thinking=_flag(e.get("COACH_THINKING", "1"), "COACH_THINKING"),
            coach_effort=_effort(e.get("COACH_EFFORT", "high")),
            coach_rate_per_min=float(e.get("COACH_RATE_PER_MIN", 6)),
            coach_rate_burst=int(e.get("COACH_RATE_BURST", 3)),
        )
