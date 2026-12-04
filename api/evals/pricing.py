"""Model prices for the eval summaries. The table lives in the app (``pokerapi.coach.pricing``)
so the coach's budget and the evals use the same numbers."""

from __future__ import annotations

from pokerapi.coach.pricing import PRICES, cost_usd

__all__ = ["PRICES", "cost_usd"]
