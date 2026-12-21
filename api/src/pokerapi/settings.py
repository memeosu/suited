"""Runtime configuration, read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from .coach.llm import DIALECTS, GEMINI_OPENAI_BASE_URL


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


def _non_negative_int(value: str, name: str) -> int:
    number = int(value)
    if number < 0:
        raise ValueError(f"{name} must be 0 or more, got {value!r}")
    return number


def _non_negative_float(value: str, name: str) -> float:
    number = float(value)
    if number < 0:
        raise ValueError(f"{name} must be 0 or more, got {value!r}")
    return number


def _positive_float(value: str, name: str) -> float:
    number = float(value)
    if number <= 0:
        raise ValueError(f"{name} must be more than 0, got {value!r}")
    return number


def _at_least_one(value: str, name: str) -> int:
    number = int(value)
    if number < 1:
        raise ValueError(f"{name} must be at least 1, got {value!r}")
    return number


def _top_k(value: str) -> int:
    number = int(value)
    if not 1 <= number <= 10:
        raise ValueError(f"RAG_TOP_K must be from 1 to 10, got {value!r}")
    return number


def _rerank(value: str) -> str:
    v = value.strip().lower()
    if v not in ("none", "llm"):
        raise ValueError(f"RAG_RERANK must be none or llm, got {value!r}")
    return v


def _effort(value: str) -> str:
    v = value.strip().lower()
    if v not in ("low", "high", "max"):
        raise ValueError(f"COACH_EFFORT must be low, high or max, got {value!r}")
    return v


def _fallback_effort(value: str) -> str:
    v = value.strip().lower()
    if v not in ("none", "low", "medium", "high"):
        raise ValueError(f"COACH_FALLBACK_EFFORT must be none, low, medium or high, got {value!r}")
    return v


def _engine(value: str) -> str:
    v = value.strip().lower()
    if v not in ("loop", "graph"):
        raise ValueError(f"COACH_ENGINE must be loop or graph, got {value!r}")
    return v


def _dialect(value: str, name: str) -> str:
    v = value.strip().lower()
    if v not in DIALECTS:
        raise ValueError(f"{name} must be one of {', '.join(DIALECTS)}, got {value!r}")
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
    TRUST_PROXY          "1": use the X-Forwarded-For hop our nearest proxy added as client IP
    PROXY_HOPS           how many trusted proxies sit in front of the app (default 1, at least 1)
    CLIENT_IP_HEADER     a header a proxy sets to the real client IP, e.g. cf-connecting-ip; it
                         wins over X-Forwarded-For when present (default: none)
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
    COACH_DIALECT        "deepseek", "gemini" or "open": which request options the coach's API
                         takes (default deepseek). "open" is for open-weight models on Ollama,
                         vLLM or the Hugging Face router (https://router.huggingface.co/v1)
    COACH_FREE           "1" or "0": the primary's answers cost nothing in the spend ledger, as
                         for a model on your own machine (default 0)
    COACH_MAX_ROUNDS     model calls per question before the coach gives up (default 6)
    COACH_RATE_PER_MIN   coach questions per minute per client IP; 0 disables (default 6)
    COACH_RATE_BURST     coach questions allowed at once before that rate applies (default 3)
    COACH_THINKING       "1" or "0": the model's thinking mode (default 1)
    COACH_EFFORT         thinking effort: low, high or max (default high)
    COACH_HARD_MODEL     model for judgement questions (was a decision right, what to do
                         differently, habits), with thinking on; "" keeps every question on
                         COACH_MODEL (default deepseek-v4-pro)
    COACH_HARD_EFFORT    thinking effort for COACH_HARD_MODEL: low, high or max (default high)
    COACH_ENABLED        "1" or "0": the coach's kill switch; 0 answers 503 (default 1)
    COACH_ENGINE         "loop" or "graph": the plain tool loop, or the LangGraph prototype that
                         rewrites an answer with ungrounded percentages once (default loop).
                         "graph" needs the [graph] extra; without it the plain loop answers
    COACH_MAX_CONCURRENT questions answered at the same time; more get 503 (default 6)
    COACH_MAX_CONCURRENT_PER_IP  questions one client address may have running at once; more
                         get 429, so one caller cannot take every slot; 0 disables (default 2)
    COACH_DEADLINE_SECONDS  wall-clock budget per question before the coach stops (default 45)
    COACH_MAX_PER_HAND   questions per hand, all time; 0 disables (default 8)
    COACH_MAX_PER_GAME_DAY  questions per game per UTC day; 0 disables (default 30)
    COACH_MAX_PER_IP_DAY questions per client address per UTC day; 0 disables (default 60)
    COACH_DAILY_BUDGET_USD  estimated model spend allowed per UTC day, all users; 0 disables
                         (default 2.0)
    COACH_HISTORY_TURNS  earlier exchanges about the same hand sent to the model (default 3)
    COACH_FALLBACK_API_KEY  key for a fallback model that answers when the primary cannot; falls
                         back to GEMINI_API_KEY. Unset means no fallback. A secret: never printed
    COACH_FALLBACK_BASE_URL  the fallback's OpenAI-compatible base URL (default Google's Gemini
                         endpoint)
    COACH_FALLBACK_MODEL model name for the fallback (default gemini-2.5-flash)
    COACH_FALLBACK_DIALECT  "gemini", "deepseek" or "open": which request options the fallback takes
                         (default gemini)
    COACH_FALLBACK_EFFORT  thinking effort for the fallback: none (thinking off), low, medium or
                         high (default low)
    COACH_FALLBACK_FREE  "1" or "0": the fallback's answers cost nothing in the spend ledger
                         (default 1)
    COACH_FALLBACK_COOLDOWN_SECONDS  after a credit or key error (401, 402, 403) from the
                         primary, skip it this long (default 600)
    COACH_PEAK_PREFER_FALLBACK  "1" or "0": during DeepSeek's peak hours ask the fallback first
                         and the primary only if it fails (default 1). No effect without a
                         fallback key
    GAMES_PER_IP_DAY     new games per client address per UTC day; 0 disables (default 50)
    RAG_ENABLED          "1" or "0": document search over the bundled corpus; 0 turns it off and
                         makes /docs/search answer 503 and the coach stop citing (default 1)
    RAG_TOP_K            passages the coach's search_docs tool returns, 1 to 10 (default 4)
    RAG_RERANK           "none" or "llm": ask the coach's model to reorder the top 10 passages
                         for the coach (default none). The reranker's own tokens are not in the
                         coach's cost ledger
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
    coach_dialect: str = "deepseek"
    coach_free: bool = False
    coach_max_rounds: int = 6
    coach_thinking: bool = True
    coach_effort: str = "high"
    coach_hard_model: str = "deepseek-v4-pro"
    coach_hard_effort: str = "high"
    coach_rate_per_min: float = 6.0
    coach_rate_burst: int = 3
    coach_enabled: bool = True
    coach_engine: str = "loop"
    coach_max_concurrent: int = 6
    coach_max_concurrent_per_ip: int = 2
    coach_deadline_seconds: float = 45.0
    coach_max_per_hand: int = 8
    coach_max_per_game_day: int = 30
    coach_max_per_ip_day: int = 60
    coach_daily_budget_usd: float = 2.0
    coach_history_turns: int = 3
    coach_fallback_api_key: str | None = field(default=None, repr=False)  # a secret
    coach_fallback_base_url: str = GEMINI_OPENAI_BASE_URL
    coach_fallback_model: str = "gemini-2.5-flash"
    coach_fallback_dialect: str = "gemini"
    coach_fallback_effort: str = "low"
    coach_fallback_free: bool = True
    coach_fallback_cooldown_seconds: float = 600.0
    coach_peak_prefer_fallback: bool = True
    games_per_ip_day: int = 50
    proxy_hops: int = 1
    client_ip_header: str = ""
    rag_enabled: bool = True
    rag_top_k: int = 4
    rag_rerank: str = "none"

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
            proxy_hops=_at_least_one(e.get("PROXY_HOPS", "1"), "PROXY_HOPS"),
            client_ip_header=(e.get("CLIENT_IP_HEADER") or "").strip().lower(),
            database_url=e.get("DATABASE_URL") or "sqlite:///./poker.db",
            telegram_bot_token=e.get("TELEGRAM_BOT_TOKEN") or None,
            table_turn_seconds=float(e.get("TABLE_TURN_SECONDS", 30)),
            table_next_hand_seconds=float(e.get("TABLE_NEXT_HAND_SECONDS", 5)),
            table_away_seconds=float(e.get("TABLE_AWAY_SECONDS", 90)),
            coach_api_key=e.get("COACH_API_KEY") or e.get("DEEPSEEK_API_KEY") or None,
            coach_base_url=e.get("COACH_BASE_URL") or "https://api.deepseek.com",
            coach_model=e.get("COACH_MODEL") or "deepseek-flash",
            coach_dialect=_dialect(e.get("COACH_DIALECT") or "deepseek", "COACH_DIALECT"),
            coach_free=_flag(e.get("COACH_FREE", "0"), "COACH_FREE"),
            coach_max_rounds=_max_rounds(e.get("COACH_MAX_ROUNDS", "6")),
            coach_thinking=_flag(e.get("COACH_THINKING", "1"), "COACH_THINKING"),
            coach_effort=_effort(e.get("COACH_EFFORT", "high")),
            coach_hard_model=e.get("COACH_HARD_MODEL", "deepseek-v4-pro").strip(),
            coach_hard_effort=_effort(e.get("COACH_HARD_EFFORT", "high")),
            coach_rate_per_min=float(e.get("COACH_RATE_PER_MIN", 6)),
            coach_rate_burst=int(e.get("COACH_RATE_BURST", 3)),
            coach_enabled=_flag(e.get("COACH_ENABLED", "1"), "COACH_ENABLED"),
            coach_engine=_engine(e.get("COACH_ENGINE") or "loop"),
            coach_max_concurrent=_at_least_one(
                e.get("COACH_MAX_CONCURRENT", "6"), "COACH_MAX_CONCURRENT"
            ),
            coach_max_concurrent_per_ip=_non_negative_int(
                e.get("COACH_MAX_CONCURRENT_PER_IP", "2"), "COACH_MAX_CONCURRENT_PER_IP"
            ),
            coach_deadline_seconds=_positive_float(
                e.get("COACH_DEADLINE_SECONDS", "45"), "COACH_DEADLINE_SECONDS"
            ),
            coach_max_per_hand=_non_negative_int(
                e.get("COACH_MAX_PER_HAND", "8"), "COACH_MAX_PER_HAND"
            ),
            coach_max_per_game_day=_non_negative_int(
                e.get("COACH_MAX_PER_GAME_DAY", "30"), "COACH_MAX_PER_GAME_DAY"
            ),
            coach_max_per_ip_day=_non_negative_int(
                e.get("COACH_MAX_PER_IP_DAY", "60"), "COACH_MAX_PER_IP_DAY"
            ),
            coach_daily_budget_usd=_non_negative_float(
                e.get("COACH_DAILY_BUDGET_USD", "2.0"), "COACH_DAILY_BUDGET_USD"
            ),
            coach_history_turns=_non_negative_int(
                e.get("COACH_HISTORY_TURNS", "3"), "COACH_HISTORY_TURNS"
            ),
            coach_fallback_api_key=(
                e.get("COACH_FALLBACK_API_KEY") or e.get("GEMINI_API_KEY") or None
            ),
            coach_fallback_base_url=e.get("COACH_FALLBACK_BASE_URL") or GEMINI_OPENAI_BASE_URL,
            coach_fallback_model=e.get("COACH_FALLBACK_MODEL") or "gemini-2.5-flash",
            coach_fallback_dialect=_dialect(
                e.get("COACH_FALLBACK_DIALECT") or "gemini", "COACH_FALLBACK_DIALECT"
            ),
            coach_fallback_effort=_fallback_effort(e.get("COACH_FALLBACK_EFFORT") or "low"),
            coach_fallback_free=_flag(e.get("COACH_FALLBACK_FREE", "1"), "COACH_FALLBACK_FREE"),
            coach_peak_prefer_fallback=_flag(
                e.get("COACH_PEAK_PREFER_FALLBACK", "1"), "COACH_PEAK_PREFER_FALLBACK"
            ),
            coach_fallback_cooldown_seconds=_non_negative_float(
                e.get("COACH_FALLBACK_COOLDOWN_SECONDS", "600"), "COACH_FALLBACK_COOLDOWN_SECONDS"
            ),
            games_per_ip_day=_non_negative_int(e.get("GAMES_PER_IP_DAY", "50"), "GAMES_PER_IP_DAY"),
            rag_enabled=_flag(e.get("RAG_ENABLED", "1"), "RAG_ENABLED"),
            rag_top_k=_top_k(e.get("RAG_TOP_K", "4")),
            rag_rerank=_rerank(e.get("RAG_RERANK", "none")),
        )
