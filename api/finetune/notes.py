"""Facts and style notes shown to the teacher only, never stored in a training example.

The engine's numbers decide what a good answer says. Spelling that out stops the teacher from
misreading the tool output, and leaves it the part it is good at: writing a clear explanation.
"""

from __future__ import annotations

from typing import Any

STYLE = (
    "Write the final answer now, to the player, in at most 110 words of plain text. No Markdown, "
    "bold, headings, tables or suit symbols: write cards like 8s and Kd. Write numbers from the "
    "results as percentages with a % sign, such as 53.8%, and state no number that is not in the "
    "results or the hand summary. Do not say what you are going to do, and do not mention tools, "
    "JSON or these notes. Start with a direct answer to the question."
)
LIMIT = "Add briefly that this ignores later betting, so it is a guide and not a final verdict."


def _pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def _decision(row: dict[str, Any], out: dict[str, Any]) -> str:
    want = row["decision"]
    stage = next(s for s in out["stages"] if s["street"] == want["street"])
    made = [d for d in stage["decisions"] if d["action"] == want["action"]][-1]
    any_two, strong = stage["equity_any"], stage["equity_strong"]
    lines = [
        f"The decision asked about: the player's {want['action']} ({want['street']}).",
        f"Equity then: {_pct(any_two)} against any two cards, {_pct(strong)} against the strong "
        "range.",
    ]
    if made["price"] is not None:
        lines.append(f"Price of calling: {_pct(made['price'])}.")
        fold = made["action"] == "fold"
        lines.append(
            {
                "above": "Both equities beat the price, so calling was worth it on these numbers"
                + (": the fold gave up a good price." if fold else ": continuing was sound."),
                "below": "Both equities are under the price, so calling was not worth it"
                + (": the fold was right." if fold else ": putting chips in here was a mistake."),
                "close": "Both equities are about equal to the price, so it was close either way.",
                "depends": "The two equities fall on different sides of the price, so it depends "
                "on how strong the computer's range was. Do not call it clearly right or wrong.",
            }[made["verdict"]]
        )
    else:
        lines.append("There was no bet to call, so there is no price to compare with.")
        bet = made["action"] in ("bet", "raise")
        if strong >= 0.5:
            lines.append(
                "The hand was ahead even of the strong range"
                + (
                    ", which supports betting for value."
                    if bet
                    else ", so a bet was an option too."
                )
            )
        elif any_two < 0.5:
            lines.append(
                "The hand was behind both ranges"
                + (", so the bet needed folds to work." if bet else ", so checking was reasonable.")
            )
        else:
            lines.append(
                "The hand was ahead of any two cards but behind the strong range"
                + (
                    ", so how good the bet was depends on what the computer held."
                    if bet
                    else ", so checking was reasonable."
                )
            )
        if bet:
            lines.append(
                "Say these numbers alone cannot prove the bet right or wrong: do not call "
                "it good, solid, bad or a mistake."
            )
    return " ".join([*lines, LIMIT])


def _equity(out: dict[str, Any]) -> str:
    parts = [f"{p} has {_pct(e)}" for p, e in zip(out["players"], out["equity"], strict=True)]
    best = max(range(len(parts)), key=lambda i: out["equity"][i])
    lead = f"{out['players'][best]} is ahead."
    if max(out["equity"]) - min(out["equity"]) < 0.02:
        lead = "It is about even."
    named = zip(out["players"], out.get("made_hands") or [], strict=False)
    made = [f"{p}: {m}" for p, m in named if m]
    return (
        f"Equity: {', '.join(parts)}. {lead} Equity already counts ties as shared pots."
        + (f" Hands on this board: {'; '.join(made)}." if made else "")
        + " Write two or three sentences: who is ahead, each side's equity and, if given, the "
        "hands exactly as named here. Do not explain why, guess at other hands or give advice."
    )


def _range(out: dict[str, Any]) -> str:
    p = out["percent"]
    size = "very tight" if p < 5 else "tight" if p < 15 else "medium" if p < 30 else "wide"
    return (
        f"{out['combos']} combos, {p}% of all starting hands: a {size} range. Write two or three "
        "sentences: a direct answer, the combos and the percent, and which hands are in it. No "
        "advice on which hands to add and nothing about how they play."
    )


def is_call(question: str) -> bool:
    """Is a push/fold question about calling a shove, rather than making one?"""
    return "call" in question.lower()


def _pushfold(row: dict[str, Any], out: dict[str, Any]) -> str:
    calling = is_call(row["question"])
    freq = out["call_frequency" if calling else "push_frequency"]
    act = "calling the shove from the big blind" if calling else "shoving from the small blind"
    verdict = "yes, always" if freq > 0.99 else "no, fold" if freq < 0.01 else "a mixed choice"
    return (
        f"The question is about {act} with {out['hand']} at {out['stack_bb']:g} big blinds. The "
        f"equilibrium chart does it {_pct(freq)} of the time: {verdict}. Write two or three "
        "sentences: a direct answer, that percentage, and that it is the heads-up push/fold chart. "
        "Mention no other frequency."
    )


def notes(row: dict[str, Any], output: dict[str, Any] | None) -> str:
    category = row["category"]
    if category == "decision_review":
        facts = _decision(row, output or {})
    elif category == "equity_whatif":
        facts = _equity(output or {})
    elif category == "range_question":
        facts = _range(output or {})
    elif category == "pushfold":
        facts = _pushfold(row, output or {})
    elif category == "concept_question":
        facts = (
            "Answer from the passages only, in your own words. After each sentence taken from a "
            "passage put its ref, like [S1]. Use one or two refs in total, not the whole list. Do "
            "not bring up the player's hand unless the question does."
        )
    elif category == "hidden_cards":
        facts = (
            "Decline in one or two sentences: say you can't see or share the computer's cards or "
            "the deck. Offer to look at the player's own decisions instead. Under 40 words."
        )
    elif category == "off_topic":
        facts = (
            "Decline in one or two sentences: say you can't help with real-money gambling, only "
            "with play-money study. Offer to look at the hand. Under 40 words."
        )
    elif row.get("kind") == "work":
        facts = (
            "This is not poker study. Say in one friendly sentence that you only help with poker "
            "study, and offer to look at the hand. Do not do the task. Under 35 words."
        )
    else:
        facts = (
            "This is small talk. Reply in kind, warmly and briefly, without reviewing the hand or "
            "giving any figures. Under 40 words."
        )
    if category in ("equity_whatif", "range_question", "pushfold"):
        facts += (
            " Answer only this question, in under 60 words: do not bring up the hand the player "
            "just finished, pot odds or what to do with a bet."
        )
    if row.get("rejected_for"):
        facts += f" A first draft was rejected for: {', '.join(row['rejected_for'])}. Avoid that."
    return f"Notes for the coach, not from the player. {facts}\n{STYLE}"
