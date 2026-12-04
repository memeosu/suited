"""Pydantic models for the v1 API contract (see docs/API.md)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_EQUITY_ITERATIONS = 2_000_000


class EquityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    players: list[str] = Field(min_length=2, max_length=10)
    board: str = Field(default="", max_length=20)
    dead: str = Field(default="", max_length=40)
    method: Literal["auto", "exact", "montecarlo"] = "auto"
    iterations: int = Field(default=100_000, ge=1, le=MAX_EQUITY_ITERATIONS)
    seed: int | None = Field(default=None, ge=0, le=2**63 - 1)

    @field_validator("players")
    @classmethod
    def _players_ok(cls, v: list[str]) -> list[str]:
        for p in v:
            if not p.strip() or len(p) > 400:
                raise ValueError("each player must be a hand or range of 1..400 characters")
        return v


class EquityResponse(BaseModel):
    equity: list[float]
    win: list[float]
    tie: list[float]
    stderr: list[float]
    samples: int
    method: Literal["exact", "montecarlo"]
    players: list[str]
    board: str
    cached: bool
    elapsed_ms: float


class RangeParseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    range: str = Field(min_length=1, max_length=2000)


class RangeParseResponse(BaseModel):
    combos: int
    percent: float
    classes: list[str]
    grid: list[list[float]]


class PushFoldRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stack_bb: float = Field(ge=1, le=50)


class PushFoldResponse(BaseModel):
    stack_bb: float
    push: dict[str, float]
    call: dict[str, float]
    push_percent: float
    call_percent: float
    exploitability_bb: float
    iterations: int
    cached: bool
    elapsed_ms: float


class HealthResponse(BaseModel):
    status: str
    version: str


class ErrorResponse(BaseModel):
    detail: str
