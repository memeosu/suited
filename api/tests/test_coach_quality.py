"""Answer quality for the hand coach: the empty-reply retry, the action order in the hand summary,
the longer passage text the coach reads, and the citation verifier. Offline, with scripted replies
and real engine code. The helpers come from test_coach and test_rag."""

from __future__ import annotations

import re

import pytest
from pokerengine.cards import to_cards
from pokerengine.game import Match
from pokerengine.table import TableHand

import pokerapi.coach.agent as agent
from pokerapi.coach.agent import CANNOT_FINISH_MESSAGE, run_coach
from pokerapi.coach.context import action_order, build_context, hand_summary
from pokerapi.coach.tools import Toolbox
from pokerapi.coach.verify import check_markers, decide_markers, verify_citations
from pokerapi.rag.chunking import Chunk
from pokerapi.rag.search import SOURCE_CHARS, Retriever, source_text

from .test_coach import FakeChat, call, ctx_for_showdown, reply
from .test_rag import corpus_retriever


def chunk(chunk_id: str, text: str, **fields) -> Chunk:
    base = dict(
        doc_id="docs/x.md",
        doc_title="Doc",
        section="Section",
        url="https://example.test/x",
        kind="markdown",
    )
    base.update(fields)
    return Chunk(chunk_id=chunk_id, text=text, **base)


# ---------------------------------------------------------------- E1: an empty reply is asked again


def test_an_empty_reply_is_asked_once_more_and_the_tokens_are_summed():
    fake = FakeChat(
        reply(text="", usage=(100, 0)),
        reply(text="Equity is your share of the pot.", usage=(120, 30)),
    )
    result = run_coach(fake, ctx=ctx_for_showdown(), question="q")
    assert result.answer == "Equity is your share of the pot."
    assert result.rounds == 2 and len(fake.requests) == 2
    assert result.input_tokens == 220 and result.output_tokens == 30
    assert result.stop_reason == "stop"


def test_two_empty_replies_fall_back_to_the_cannot_finish_message():
    # Two empty replies, then an empty wrap-up: nothing left to show.
    fake = FakeChat(reply(text=""), reply(text="   "), reply(text=""))
    result = run_coach(fake, ctx=ctx_for_showdown(), question="q")
    assert result.answer == CANNOT_FINISH_MESSAGE
    assert result.rounds == 3 and len(fake.requests) == 3


def test_the_retry_counts_toward_max_rounds():
    # The empty reply is not retried within the cap; only the wrap-up follows it.
    fake = FakeChat(reply(text=""), reply(text=""))
    result = run_coach(fake, ctx=ctx_for_showdown(), question="q", max_rounds=1)
    assert result.answer == CANNOT_FINISH_MESSAGE
    assert result.rounds == 2 and len(fake.requests) == 2
    assert fake.requests[1]["tools"] == []


def test_the_retry_counts_toward_the_deadline():
    times = iter([0.0, 99.5, 99.5, 99.5])
    fake = FakeChat(reply(text=""))
    result = run_coach(
        fake,
        ctx=ctx_for_showdown(),
        question="q",
        deadline=100.0,
        clock=lambda: next(times),
    )
    assert result.answer == CANNOT_FINISH_MESSAGE
    assert result.stop_reason == "deadline" and len(fake.requests) == 1


def test_a_retried_reply_can_still_call_tools():
    fake = FakeChat(
        reply(text=""),
        reply(tool_calls=[call("c1", "review_hand", "{}")]),
        reply(text="The hand was close."),
    )
    result = run_coach(fake, ctx=ctx_for_showdown(), question="q")
    assert result.answer == "The hand was close."
    assert [c.name for c in result.tool_calls] == ["review_hand"]


def test_a_reply_cut_off_at_the_length_limit_is_not_asked_again():
    # Not asked again the same way: the one follow-up is the wrap-up, with thinking off.
    fake = FakeChat(reply(text="", finish="length"), reply(text=""))
    result = run_coach(fake, ctx=ctx_for_showdown(), question="q")
    assert result.answer == CANNOT_FINISH_MESSAGE and len(fake.requests) == 2
    assert fake.requests[1]["thinking"] is False


# ---------------------------------------------------------------- E2: who acts first


def _heads_up_view(first_button: int):
    match = Match(10_000, small_blind=50, big_blind=100, first_button=first_button)
    hand = match.start_hand(deck=to_cards("AsAh" + "KdKc" + "Td7c2h9s3d"))
    while hand.actor is not None:
        seat = hand.actor
        action = "call" if match.view(seat)["legal"]["call_amount"] else "check"
        hand.act(seat, action, sequence=hand.sequence)
    return match.view(0)


def test_heads_up_the_button_acts_first_before_the_flop_and_last_after_it():
    ctx = ctx_for_showdown()  # the person is the button
    summary = hand_summary(ctx)
    assert (
        "Action order: before the flop, the first to act is you and the last is the computer. "
        "After the flop, the first to act is the computer and the last is you."
    ) in summary


def test_heads_up_when_the_computer_is_the_button_the_order_follows_the_button():
    view = _heads_up_view(first_button=1)
    assert view["button"] == 1
    order = action_order(view)
    assert order == {
        "preflop_first": 1,
        "preflop_last": 0,
        "postflop_first": 0,
        "postflop_last": 1,
    }
    summary = hand_summary(build_context(2, view, []))
    assert (
        "before the flop, the first to act is the computer and the last is you. After the flop, "
        "the first to act is you and the last is the computer."
    ) in summary


def test_three_handed_the_seat_after_the_big_blind_acts_first_before_the_flop():
    hand = TableHand([10_000, 10_000, 10_000], button=0, deck=to_cards("2c3d4h5s6c7dAhKh9s8c3h"))
    view = hand.view(0)
    assert action_order(view) == {
        "preflop_first": 0,  # the button, the seat after the big blind (seat 2)
        "preflop_last": 2,
        "postflop_first": 1,  # the first seat after the button
        "postflop_last": 0,
    }


def test_a_seat_that_folded_before_the_flop_is_skipped_after_it():
    hand = TableHand([10_000] * 4, button=0, deck=to_cards("2c3d4h5s6c7dAhKh9s8c3h8d2s4d6h"))
    # Preflop: seat 3 acts first (after the big blind in seat 2); seat 3 and the button fold.
    hand.act(3, "fold", sequence=hand.sequence)
    hand.act(0, "fold", sequence=hand.sequence)
    hand.act(1, "call", sequence=hand.sequence)
    hand.act(2, "check", sequence=hand.sequence)
    assert hand.street.value == "flop"
    view = hand.view(0)
    order = action_order(view)
    assert order["preflop_first"] == 3 and order["preflop_last"] == 2
    assert order["postflop_first"] == 1  # the first seat after the button still in the hand
    assert order["postflop_last"] == 2  # seat 2 is the last one left after the button


def test_the_order_line_never_names_the_computers_cards():
    summary = hand_summary(ctx_for_showdown())
    order_line = next(line for line in summary.splitlines() if line.startswith("Action order"))
    assert re.search(r"\b[2-9TJQKA][cdhs]\b", order_line) is None  # no card in the line
    assert "KdKc" not in summary.replace(" ", "")


# ---------------------------------------------------------------- E3: the longer passage text


def test_source_text_adds_the_next_piece_of_the_same_section_only():
    same = [
        chunk("doc--a--0", "first piece"),
        chunk("doc--a--1", "second piece"),
        chunk("doc--b--0", "another section"),
    ]
    retriever = Retriever.from_chunks(same)
    assert source_text(retriever, "doc--a--0") == "first piece\n\nsecond piece"
    assert source_text(retriever, "doc--a--1") == "second piece"
    assert source_text(retriever, "doc--b--0") == "another section"


def test_source_text_does_not_join_a_piece_of_another_section_or_document():
    retriever = Retriever.from_chunks(
        [
            chunk("doc--a--0", "one"),
            chunk("doc--a--1", "two", section="Other"),
            chunk("doc--c--0", "three", doc_id="docs/y.md"),
            chunk("doc--c--1", "four", doc_id="docs/y.md"),
        ]
    )
    assert source_text(retriever, "doc--a--0") == "one"
    assert source_text(retriever, "doc--c--0") == "three\n\nfour"


def test_source_text_is_capped_and_unknown_chunks_are_an_error():
    retriever = Retriever.from_chunks([chunk("big--a--0", "x" * 3000)])
    assert len(source_text(retriever, "big--a--0")) == SOURCE_CHARS == 2000
    with pytest.raises(KeyError):
        source_text(retriever, "missing--a--0")


def test_search_docs_shows_the_next_piece_so_the_model_reads_what_the_verifier_checks():
    retriever = Retriever.from_chunks(
        [
            chunk("doc--a--0", "Short all-in: a bet of every chip that is not a full raise."),
            chunk("doc--a--1", "Such a bet does not reopen betting for players who already acted."),
        ]
    )
    box = Toolbox(ctx_for_showdown(), retriever=retriever, top_k=1)
    out, is_error = box.run("search_docs", {"query": "short all-in bet"})
    assert is_error is False
    (result,) = out["results"]
    assert "does not reopen betting" in result["text"]
    assert box.sources["S1"].text == result["text"]


# ---------------------------------------------------------------- E4: the citation verifier


PASSAGES = {
    "S1": "The big blind posts one big blind before the cards are dealt.",
    "S2": "Equity is your share of the pot if the hand went to showdown with every card dealt.",
}


def test_a_clearly_supported_sentence_keeps_its_ref():
    answer = "Equity is your share of the pot if the hand went to showdown. [S2]"
    verified = verify_citations(answer, PASSAGES)
    assert verified.answer == answer
    assert verified.reattributed == 0 and verified.removed == 0


def test_an_off_topic_sentence_loses_its_ref_and_is_kept():
    verified = verify_citations("Bananas grow best in warm climates. [S2]", PASSAGES)
    assert verified.answer == "Bananas grow best in warm climates."
    assert verified.removed == 1 and verified.reattributed == 0


def test_a_sentence_matching_another_returned_ref_is_moved_to_it():
    answer = "Equity is your share of the pot if the hand went to showdown [S1]."
    verified = verify_citations(answer, PASSAGES)
    assert verified.answer == "Equity is your share of the pot if the hand went to showdown [S2]."
    assert verified.reattributed == 1 and verified.removed == 0


def test_adjacent_markers_are_judged_one_by_one():
    related_and_off = verify_citations(
        "Equity is your share of the pot if the hand went to showdown [S1][S2].", PASSAGES
    )
    assert related_and_off.answer == (
        "Equity is your share of the pot if the hand went to showdown [S2]."
    )
    assert related_and_off.removed == 1 and related_and_off.reattributed == 0

    both_off = verify_citations("Bananas grow best in warm climates [S1][S2].", PASSAGES)
    assert both_off.answer == "Bananas grow best in warm climates."
    assert both_off.removed == 2


def test_a_move_to_a_ref_the_sentence_already_cites_is_a_removal():
    answer = "The big blind posts one big blind before the cards are dealt [S1][S2]."
    passages = {
        "S1": "The big blind posts one big blind before the cards are dealt.",
        "S2": "Equity is your share of the pot.",
    }
    verified = verify_citations(answer, passages)
    assert verified.answer == "The big blind posts one big blind before the cards are dealt [S1]."
    assert verified.removed == 1


def test_a_sentence_with_no_content_words_keeps_its_marker():
    verified = verify_citations("42 and 7 [S1].", PASSAGES)
    assert verified.answer == "42 and 7 [S1]."
    assert verified.removed == 0


def test_a_sentence_that_opens_with_a_marker_belongs_to_the_one_before_it():
    checks = check_markers("Equity is your share of the pot. [S2] Bananas are yellow.", PASSAGES)
    assert [c.marker.ref for c in checks] == ["S2"]
    assert checks[0].claim == "Equity is your share of the pot."


def test_the_decision_is_exposed_for_calibration():
    checks = check_markers("Bananas grow best in warm climates. [S2]", PASSAGES)
    assert decide_markers(checks) == [("remove", None)]
    assert decide_markers(checks, threshold=-1.0) == [("keep", "S2")]


def test_the_coach_removes_the_unsupported_marker_and_rebuilds_the_citations():
    retriever = corpus_retriever()
    fake = FakeChat(
        reply(tool_calls=[call("c1", "search_docs", '{"query": "short all-in reopen"}')]),
        reply(text="Bananas grow best in warm climates [S1]. A short all-in does not reopen [S1]."),
    )
    result = run_coach(fake, ctx=ctx_for_showdown(), question="q", retriever=retriever)
    assert "Bananas" in result.answer and "[S1]" in result.answer
    assert result.answer.startswith("Bananas grow best in warm climates. ")
    assert result.removed_citations == 1
    assert [c.ref for c in result.citations] == ["S1"]


def test_without_a_retriever_the_verifier_is_not_called(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("the verifier ran without a retriever")

    monkeypatch.setattr(agent, "verify_citations", fail)
    fake = FakeChat(reply(text="Equity is your share of the pot."))
    result = run_coach(fake, ctx=ctx_for_showdown(), question="q")
    assert result.answer == "Equity is your share of the pot."
    assert result.removed_citations == 0 and result.reattributed_citations == 0
