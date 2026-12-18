"""Which model a question deserves: the stronger model for judgement calls, the default for lookups.

Questions that ask whether a decision was right, what to do differently, or about habits need the
most reasoning, and in the evals the stronger model scored best on them. Lookups such as a
definition, an equity or a range size do not, so they stay on the cheaper default model.
"""

from __future__ import annotations

import re

_HARD = re.compile(
    r"\b("
    r"should|shouldn't|would you|differently|instead|mistake|mistakes|wrong|right|good|bad|"
    r"better|best|worse|why|decision|decisions|played|play it|line|leak|leaks|habit|habits|"
    r"improve|fix|plan|exploit|was it|did i"
    r")\b",
    re.IGNORECASE,
)


def is_hard_question(question: str) -> bool:
    """True for a question that asks for judgement about play, not a lookup."""
    return bool(_HARD.search(question))
