"""Check that the coach's percentages come from something it was given.

This is a cheap guard, not proof. It catches numbers the model made up, such as "55%" when the
tools said 42%. Fractions such as "0.42", the tools' own form for equities and prices, are
checked the same way. Other numbers (chip counts, card ranks) are not checked: they are easy to
get right from the hand summary, and checking them would flag too much.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

# A minus sign counts only when it does not join two numbers: "47-49%" is a range, not -49.
_SIGNED = r"(?:(?<![\w.])-)?\d+(?:\.\d+)?"
_NUMBER = re.compile(_SIGNED)
_PERCENT = re.compile(rf"({_SIGNED})\s*(?:%|percent\b)", re.IGNORECASE)
# A fraction written as a decimal, such as 0.42 or .42, that is not a percentage.
_FRACTION = re.compile(r"(?<![\w.])0?\.\d+(?![\d.])(?!\s*(?:%|percent\b))", re.IGNORECASE)


def extract_percentages(text: str) -> list[float]:
    """Numbers written as percentages: "42%", "42.5 %" and "42 percent"."""
    return [float(m.group(1)) for m in _PERCENT.finditer(text)]


def _add(value: float, is_fraction_candidate: bool, out: list[float]) -> None:
    out.append(value)
    # Equities and frequencies come as fractions (0.4231), and the model writes them as 42.31%.
    if is_fraction_candidate and 0.0 <= value <= 1.0:
        out.append(value * 100.0)


def _collect(value: Any, out: list[float]) -> None:
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, int):
        out.append(float(value))
    elif isinstance(value, float):
        _add(value, True, out)
    elif isinstance(value, str):
        for m in _NUMBER.finditer(value):
            token = m.group(0)
            _add(float(token), "." in token, out)
    elif isinstance(value, dict):
        for item in value.values():
            _collect(item, out)
    elif isinstance(value, list | tuple):
        for item in value:
            _collect(item, out)


def grounded_values(*sources: Any) -> list[float]:
    """Every number in the sources, plus x100 for each fraction in [0, 1].

    Sources may be dicts, lists, strings or numbers; they are walked recursively.
    """
    found: list[float] = []
    for source in sources:
        _collect(source, found)
    return found


def check_numbers(answer: str, sources: Iterable[Any], tol: float = 0.6) -> list[str]:
    """Percentages and decimal fractions in ``answer`` that no source supports, as written,
    without repeats.

    A percentage is supported when it is within ``tol`` points of a grounded value. The
    tolerance covers rounding ("42%" for 42.31) without accepting a different number. A
    fraction gets the same tolerance on its own scale ("0.42" for 0.4231).
    """
    grounded = grounded_values(*sources)
    flagged: list[str] = []
    found = [(m.group(0), float(m.group(1)), tol) for m in _PERCENT.finditer(answer)]
    found += [(m.group(0), float(m.group(0)), tol / 100) for m in _FRACTION.finditer(answer)]
    for written, value, within in found:
        if written in flagged:
            continue
        if not any(abs(value - g) <= within for g in grounded):
            flagged.append(written)
    return flagged
