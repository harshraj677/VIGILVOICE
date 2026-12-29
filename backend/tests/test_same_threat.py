"""Which findings are about the same statement, and what a refused key or model means.

Pure rules: no database and no request. All words are invented.
"""
from __future__ import annotations

import pytest

from vigilvoice.provider import REFUSAL_WAITS_S, Refusals, explain, retry_after, setup_fault
from vigilvoice.same_threat import (Statement, already_judged, different_targets, said,
                                    same_statement)

NEAR = 60_000
LINE = "I will break Ravi's legs, and Suresh will not wake up tomorrow."


def about(target: str | None, quote: str, line: str = LINE, segment: int = 1,
          start: int = 0, channel: str = "inmate") -> Statement:
    return Statement(target, (said(segment, channel, quote, line, start, start + 3000),))


RAVI = about("Ravi", "I will break Ravi's legs")
SURESH = about("Suresh", "Suresh will not wake up tomorrow")


@pytest.mark.parametrize(("a", "b", "apart"), [
    ("Ravi", "Suresh", True), ("Ram", "Ramesh", True), ("राम", "रमेश", True),
    ("Ravi", "ravi", False), ("ರವಿ", "ರವಿಗೆ", False), ("him", "Ravi", False),
    (None, "Ravi", False), ("उसको", "रवि", False)])
def test_targets_differ_only_when_both_are_named(a: str | None, b: str | None,
                                                 apart: bool) -> None:
    assert different_targets(a, b) is apart and different_targets(b, a) is apart


@pytest.mark.parametrize("one_reply", [True, False])
def test_two_statements_of_one_line_are_two(one_reply: bool) -> None:
    assert not same_statement(RAVI, SURESH, NEAR, one_reply)
    assert not same_statement(SURESH, RAVI, NEAR, one_reply)


def test_the_same_words_read_again_are_one() -> None:
    assert same_statement(about("Ravi", "break Ravi's legs"), RAVI, NEAR, False)
    # Another reading may name the target in another way.
    assert same_statement(about("the witness", "I will break Ravi's legs"), RAVI, NEAR, False)


def test_near_in_time_is_not_enough_but_the_same_words_again_are() -> None:
    first = about(None, "you will pay", "You will pay.", 1, 0)
    assert same_statement(about(None, "you will pay", "You will pay!", 2, 5000), first, NEAR, False)
    assert not same_statement(about(None, "watch your back", "Watch your back.", 2, 5000), first,
                              NEAR, False)
    assert not same_statement(about(None, "you will pay", "You will pay.", 9, 500_000), first,
                              NEAR, False)
    assert not same_statement(about(None, "you will pay", "You will pay.", 2, 5000, "outside"),
                              first, NEAR, False)


def test_a_decision_covers_its_own_words_and_target_only() -> None:
    assert already_judged(RAVI, [RAVI]) and already_judged(about("Ravi", "break Ravi's legs"),
                                                           [RAVI])
    assert not already_judged(SURESH, [RAVI]) and not already_judged(RAVI, [])
    # The same words about somebody else, and much more than was judged.
    assert not already_judged(about("Suresh", "I will break Ravi's legs"), [RAVI])
    short = about("Ravi", "Ravi's legs")
    assert not already_judged(about("Ravi", LINE), [short])


@pytest.mark.parametrize(("status", "words", "code"), [
    (401, "", "auth:401"), (403, "permission_denied", "auth:403"), (404, "not found", "model:404"),
    (429, "resource_exhausted", None), (500, "internal", None), (400, "invalid argument", None)])
def test_only_faults_of_the_setup_are_called_that(status: int, words: str,
                                                  code: str | None) -> None:
    assert setup_fault(status, words) == code


def test_refusals_end_and_are_explained_without_secrets() -> None:
    refusals = Refusals()
    assert [refusals.next_wait() for _ in range(5)] == [*REFUSAL_WAITS_S, float("inf"),
                                                        float("inf")]
    refusals.clear()
    assert refusals.next_wait() == REFUSAL_WAITS_S[0]
    for code in ("auth:401", "auth:403", "model:404", "refused:400", "no_transcriber", "?"):
        assert explain(code).endswith(".")
    assert "404" in explain("model:404") and "403" in explain("auth:403")


def test_the_wait_google_asks_for_is_read() -> None:
    assert retry_after('"retrydelay": "42s"') == 42
    assert retry_after("please retry in 12.5s.") == 12.5
    assert retry_after("too many requests") is None
