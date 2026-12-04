"""Model prices, in one place. Used for the cost estimates in eval summaries and for the
coach's daily budget.

Values are US dollars per 1M tokens at PEAK rates (01:00-04:00 and 06:00-10:00 UTC, Monday to
Friday). Off-peak is half of these. Cached input is billed at the cache-hit rate.
Check https://api-docs.deepseek.com/quick_start/pricing before trusting a new number.
"""

from __future__ import annotations

from datetime import UTC, datetime

# DeepSeek's peak hours, in UTC, Monday to Friday: (start hour inclusive, end hour exclusive).
PEAK_WINDOWS_UTC = ((1, 4), (6, 10))

PRICES = {
    "deepseek-flash": {"input_cache_hit": 0.006, "input_cache_miss": 0.30, "output": 1.20},
    "deepseek-v4-pro": {"input_cache_hit": 0.044, "input_cache_miss": 1.32, "output": 3.96},
}

# The most expensive known model. A model with no price is charged at this rate, so the budget
# still applies when a model name is missing from the table.
_CEILING_MODEL = "deepseek-v4-pro"


def is_peak(now: datetime) -> bool:
    """True when ``now`` falls in a peak window: Monday to Friday, in UTC. An aware datetime is
    converted to UTC first; a naive one is taken as UTC."""
    utc = now.replace(tzinfo=UTC) if now.tzinfo is None else now.astimezone(UTC)
    if utc.weekday() >= 5:
        return False
    return any(start <= utc.hour < end for start, end in PEAK_WINDOWS_UTC)


def cost_usd(
    model: str, *, input_tokens: int, cache_hit_tokens: int, output_tokens: int
) -> float | None:
    """Estimated cost of one call at peak rates, or ``None`` for a model with no price."""
    price = PRICES.get(model)
    if price is None:
        return None
    hit = min(max(cache_hit_tokens, 0), input_tokens)
    miss = input_tokens - hit
    return (
        hit * price["input_cache_hit"]
        + miss * price["input_cache_miss"]
        + output_tokens * price["output"]
    ) / 1_000_000


def cost_usd_or_ceiling(
    model: str, input_tokens: int, cache_hit_tokens: int, output_tokens: int
) -> float:
    """The cost of one call, or at the most expensive known price when the model has none."""
    cost = cost_usd(
        model,
        input_tokens=input_tokens,
        cache_hit_tokens=cache_hit_tokens,
        output_tokens=output_tokens,
    )
    if cost is None:
        cost = cost_usd(
            _CEILING_MODEL,
            input_tokens=input_tokens,
            cache_hit_tokens=cache_hit_tokens,
            output_tokens=output_tokens,
        )
    assert cost is not None  # the ceiling model is in PRICES
    return cost
