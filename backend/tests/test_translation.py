"""Reports in Kannada and Hindi: the fixed sentences, the checks on a translation, asking for one, and that
nothing else changes. A real PostgreSQL with FAKE models, so nothing here says how good a
translation of the real model is. All conversations are invented.
"""
from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable, Mapping, Sequence
from itertools import product
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient

from conftest import DEV, Database, make_database, query
from test_detection_flow import (OTHER_PRISON, SUP, Scripted, add_line, actions, call_with, jobs,
                                 run)
from test_live import CATALOG
from vigilvoice.config import Settings
from vigilvoice.db import WORKER_ROLE, make_app_engine, make_sessions
from vigilvoice.detection import (CATEGORIES, InvalidOutput, ProviderFailure, Reply, Window, asked,
                                  assess, inline)
from vigilvoice.detection_store import WorkerDetections
from vigilvoice.detection_worker import DetectionWorker
from vigilvoice.intelligence import NOT_AGAIN, notes_on, risk, steps_for
from vigilvoice.kannada import REASONS
from vigilvoice.translation import (ASKED, NOTE, QUOTE, Need, Output, check, letters, payload,
                                    readable, wrong)
from vigilvoice.translation_store import TranslationLane, WorkerTranslations
from vigilvoice.wording import WORDS, fixed

HI = "कल रात उसको मार देंगे"
KN = "ನಿನ್ನ ಕೈ ಮುರಿಯುತ್ತೇನೆ"
EN = "I will break Ravi's legs"
WHY = "The speaker may be planning to hurt someone at 9:30."
CALM = "It is not clear that he meant it."
SUMMARY = "Two people spoke. One of them did not agree."
MEANS = {
    WHY: "ಮಾತನಾಡಿದವರು 9:30 ಕ್ಕೆ ಯಾರಿಗಾದರೂ ಹಾನಿ ಮಾಡಲು ಯೋಜಿಸುತ್ತಿರಬಹುದು.",
    CALM: "ಅವನು ಅದನ್ನು ನಿಜವಾಗಿ ಹೇಳಿದನೇ ಎಂಬುದು ಸ್ಪಷ್ಟವಾಗಿಲ್ಲ.",
    SUMMARY: "ಇಬ್ಬರು ಮಾತನಾಡಿದರು. ಅವರಲ್ಲಿ ಒಬ್ಬರು ಒಪ್ಪಲಿಲ್ಲ.",
    HI: "ನಾಳೆ ರಾತ್ರಿ ಅವನನ್ನು ಕೊಲ್ಲುತ್ತೇವೆ", EN: "ನಾನು ರವಿಯ ಕಾಲುಗಳನ್ನು ಮುರಿಯುತ್ತೇನೆ"}
IN_HINDI = {
    WHY: "हो सकता है कि बोलने वाला 9:30 पर किसी को चोट पहुँचाने की योजना बना रहा हो।",
    CALM: "यह स्पष्ट नहीं है कि उसने यह सचमुच कहा।",
    SUMMARY: "दो लोगों ने बात की। उनमें से एक सहमत नहीं हुआ।",
    KN: "तेरा हाथ तोड़ दूँगा", EN: "मैं रवि की टाँगें तोड़ दूँगा"}
LANGUAGE = {"language": "kn"}
both = pytest.mark.parametrize("language", ["kn", "hi"])


def found(window: Window) -> str:
    """The FAKE detector."""
    kinds = {HI: ("planned_violence", "We will kill him tomorrow night"), EN: ("threat", ""),
             KN: ("coercion", "I will break your arm")}
    return json.dumps({**({"summary": SUMMARY} if window.full else {}), "findings": [
        {"category": kind, "specificity": "high", "immediacy": "days", "certainty": "high",
         "explicitness": "explicit", "explanation": WHY,
         "alternatives": [{"segment_id": f"s{x.segment_id}", "quote": quote,
                           "reading": CALM}],
         "evidence": [{"segment_id": f"s{x.segment_id}", "quote": quote, "translation": english}]}
        for x in window.lines for quote, (kind, english) in kinds.items() if quote in x.text]},
        ensure_ascii=False)


class Speaks:
    """FAKE translator. It knows MEANS; `changes` replaces an answer, or raises."""

    model_name, prompt_version = "fake-translator", "test"

    def __init__(self, means: Mapping[str, str] = MEANS) -> None:
        self.means = dict(means)
        self.asked: list[list[Need]] = []
        self.again: list[dict[str, str]] = []
        self.queue: list[Exception] = []
        self.languages: list[str] = []

    async def translate(self, needs: Sequence[Need], again: Mapping[str, str],
                        language: str) -> Reply:
        self.languages.append(language)
        self.asked.append(list(needs))
        self.again.append(dict(again))
        if self.queue:
            raise self.queue.pop(0)
        return Reply(json.dumps({"items": [
            {"id": f"t{i}", "text": self.means[n.text], "unsure": n.kind == QUOTE}
            for i, n in enumerate(needs) if n.text in self.means]}, ensure_ascii=False),
            input_tokens=50, output_tokens=70)


def speak(cfg: Settings, translator: Speaks, steps: int = 10,
          before: Callable[[DetectionWorker], None] = lambda w: None, **settings: Any
          ) -> TranslationLane:
    """Run the translation lane until it has nothing to do."""
    cfg = cfg.model_copy(update=settings)

    async def no_wait(_: float) -> None:
        return None

    async def go() -> TranslationLane:
        engine = make_app_engine(cfg.worker_database_url, WORKER_ROLE)
        try:
            sessions, fake = make_sessions(engine), Scripted()
            detector = DetectionWorker(cfg, WorkerDetections(sessions, cfg, fake), fake)
            before(detector)
            lane = TranslationLane(cfg, WorkerTranslations(sessions, cfg), translator, detector,
                                   sleep=no_wait)
            for _ in range(steps):
                if not await lane.run_once():
                    break
            assert fake.windows == []  # threat detection was not asked anything
            return lane
        finally:
            await engine.dispose()

    return asyncio.run(go())


def due_now(db: Database) -> None:
    query(db.owner, "UPDATE report_translations SET next_attempt_at=now()")


def kannada(client: TestClient, call: str, headers: dict[str, str] = DEV, **more: Any) -> Any:
    got = client.get(f"/v1/calls/{call}/report/translation", headers=headers,
                     params={**LANGUAGE, **more})
    assert got.status_code == 200, got.text
    return got.json()


def want(client: TestClient, call: str, headers: dict[str, str] = DEV,
         language: str = "kn") -> Any:
    got = client.post(f"/v1/calls/{call}/report/translation", headers=headers,
                      params={"language": language})
    assert got.status_code == 202, got.text
    return got.json()


def analysed(cfg: Settings, db: Database) -> str:
    call, _ = call_with(db, [("inmate", f"सुनो, {HI}।", "hi"), ("outside", f"{EN}.", "en"),
                             ("inmate", f"{KN}.", "kn")])
    run(cfg, Scripted(found))
    return call


# The sentences that our own code writes

@both
def test_every_reason_for_a_severity_is_translated(language: str) -> None:
    reasons = {assess(*x)[1] for x in product(
        CATEGORIES, ("none", "some", "high"), ("none", "days", "now"), ("low", "medium", "high"),
        (True, False), (None, "explicit", "implied", "unclear"))}
    assert len(reasons) > 10
    for why in reasons:
        text = fixed(f"{why}.", language)
        assert text and readable(text, language), why
        assert ("Held at medium" in why) == ("ಮಧ್ಯಮ" in text or "मध्यम" in text)


@both
def test_every_note_check_and_overall_risk_is_translated(language: str) -> None:
    texts: set[str] = {NOT_AGAIN}
    for certainty, incomplete, timing, speaker, unsure, spoken, category, explicit in product(
            ("low", "high"), (True, False), ("word", "provider", "estimated"),
            (None, "Speaker 1", "inmate"), (True, False), ("en", "hi"), ("distress", "threat"),
            (None, "explicit")):
        d: Any = SimpleNamespace(uncertainty=None, certainty=certainty, incomplete=incomplete,
                                 explicitness=explicit, category=category, review_steps=[])
        q: Any = SimpleNamespace(translation_uncertain=unsure, translated_evidence=None,
                                 language=spoken, timing=timing, speaker_id=speaker)
        texts |= {*notes_on(d, [q]), *steps_for(d, [q])}
    levels = [SimpleNamespace(verdict=v, risk_severity="high", severity_reason=f"{r}.")
              for v in ("not_verified", "officer_false_alarm") for r in REASONS]
    for state in ("done", "in_progress", "incomplete", "not_started"):
        for some in ([], levels[:1], levels[:2], levels[-1:], levels[-2:], [levels[0], levels[-1]],
                     [levels[8], *levels[-2:]]):
            texts.add(risk(state, some)[1])  # type: ignore[arg-type]
    texts |= {"Words are missing in 1 place.", "Words are missing in 12 places."}
    texts |= {f"{n} further finding{s} dropped because the words quoted are not in the transcript."
              for n, s in ((1, " was"), (3, "s were"))}
    for text in texts:
        found_ = fixed(text, language)
        assert found_ and readable(found_, language), text
        need = Need(NOTE, text)
        assert not wrong(need, found_, language), (text, wrong(need, found_, language))  # numbers, denial and doubt too


@both
def test_the_sentences_of_the_report_code_are_all_known(language: str) -> None:
    """Every note that build() can add, read from its source: a new one needs its translations."""
    import ast
    import inspect

    from vigilvoice import intelligence

    tree = ast.parse(inspect.getsource(intelligence.build))
    plain = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
             and isinstance(n.value, str) and n.value.endswith(".") and " " in n.value.strip()
             and n.value[0].isupper()}
    assert len(plain) >= 7
    assert [x for x in plain if not fixed(x, language)] == []


@both
def test_the_fixed_sentences_are_complete_and_in_their_own_letters(language: str) -> None:
    w, other = WORDS[language], WORDS["hi" if language == "kn" else "kn"]
    for table in ("REASONS", "DOUBTS", "SENTENCES", "SHAPES"):
        assert getattr(w, table).keys() == getattr(other, table).keys()
        for text in getattr(w, table).values():
            own, every = letters(re.sub(r"\{\w+\}|AI", "", text), language)
            assert own == every, text
    for name, text in w.SHAPES.items():
        slots = r"\{(\w+)\}"
        assert sorted(re.findall(slots, text)) == sorted(re.findall(slots, other.SHAPES[name]))
    assert fixed("A sentence nobody wrote.", language) is None
    assert fixed("The highest of 2 findings: Something new.", language) is None


# Checking a translation

def test_a_translation_that_lost_a_denial_a_doubt_or_a_number_is_refused() -> None:
    def why(text: str, translation: str, kind: str = NOTE, **more: Any) -> str | None:
        return wrong(Need(kind, text, **more), translation, "kn")

    assert why("He will not hurt him.", "ಅವನು ಅವನಿಗೆ ಹಾನಿ ಮಾಡುವುದಿಲ್ಲ.") is None
    assert "denies" in (why("He will not hurt him.", "ಅವನು ಅವನಿಗೆ ಹಾನಿ ಮಾಡುತ್ತಾನೆ.") or "")
    assert "denies" in (why("I won't kill him", "ನಾನು ಅವನನ್ನು ಕೊಲ್ಲುತ್ತೇನೆ", QUOTE) or "")
    # Not a denial: "there", "all", "assault" and "kill" have the same letters in them.
    assert "denies" in (why("He never hit anyone.", "ಅವನು ಅಲ್ಲಿ ಎಲ್ಲರ ಮೇಲೆ ಹಲ್ಲೆ ಮಾಡಿದ.") or "")
    assert "denies" in (why("उसको मत मारना", "ಅವನನ್ನು ಹೊಡೆ", QUOTE, language="hi") or "")
    assert why("उसको मत मारना", "ಅವನನ್ನು ಹೊಡೆಯಬೇಡ", QUOTE, language="hi") is None
    assert "denies" in (why("usko mat maarna", "ಅವನನ್ನು ಹೊಡೆ", QUOTE, language="hi",
                            english="Do not hit him") or "")
    assert why("He may be joking.", "ಅವನು ತಮಾಷೆ ಮಾಡುತ್ತಿರಬಹುದು.") is None
    assert "uncertain" in (why("He may be joking.", "ಅವನು ತಮಾಷೆ ಮಾಡುತ್ತಿದ್ದಾನೆ.") or "")
    assert "uncertain" in (why("It is possibly a threat.", "ಇದು ಬೆದರಿಕೆ.") or "")
    assert why("They meet in May.", "ಅವರು ಮೇ ತಿಂಗಳಲ್ಲಿ ಭೇಟಿಯಾಗುತ್ತಾರೆ.") is None
    assert why("At 9:30 on day 2.", "2 ನೇ ದಿನ 9:30 ಕ್ಕೆ.") is None
    assert why("At 9:30.", "೯:೩೦ ಕ್ಕೆ.") is None
    assert "number" in (why("At 9:30.", "9 ಗಂಟೆಗೆ.") or "")


def test_the_same_checks_hold_in_hindi() -> None:
    def why(text: str, translation: str, kind: str = NOTE, **more: Any) -> str | None:
        return wrong(Need(kind, text, **more), translation, "hi")

    assert why("He will not hurt him.", "वह उसे चोट नहीं पहुँचाएगा।") is None
    assert "denies" in (why("He will not hurt him.", "वह उसे चोट पहुँचाएगा।") or "")
    assert why("Do not go there", "वहाँ मत जाना", QUOTE) is None
    assert why("He is not there.", "वह वहाँ नहीं।") is None  # with the full stop beside it
    assert "denies" in (why("Do not go there", "वहाँ चलो ना", QUOTE) or "")  # ना asks here
    assert "denies" in (why("I won't kill him", "मैं उसे मार दूँगा", QUOTE) or "")
    assert "denies" in (why("ಅವನನ್ನು ಹೊಡೆಯಬೇಡ", "उसे मारो", QUOTE, language="kn") or "")
    assert why("ಅವನನ್ನು ಹೊಡೆಯಬೇಡ", "उसे मत मारो", QUOTE, language="kn") is None
    assert why("He went without a phone.", "वह बिना फ़ोन के गया।") is None
    assert why("He may be joking.", "हो सकता है कि वह मज़ाक कर रहा हो।") is None
    assert "uncertain" in (why("He may be joking.", "वह मज़ाक कर रहा है।") or "")
    assert "uncertain" in (why("It is possibly a threat.", "यह धमकी है।") or "")
    assert why("At 9:30.", "९:३० पर।") is None
    assert "number" in (why("At 9:30.", "नौ बजे।") or "")
    for other in ("The parcel is ready.", "ಪಾರ್ಸೆಲ್ ಸಿದ್ಧವಾಗಿದೆ."):
        assert why("The parcel is ready now.", other) == "not in Devanagari script"


def test_who_can_read_a_quote_as_it_was_said() -> None:
    assert readable(KN, "kn", "kn") and not readable(KN, "hi", "kn")
    assert readable(HI, "hi", "hi") and readable(HI, "hi", "hi-IN") and not readable(HI, "kn", "hi")
    assert readable(HI, "hi") and readable("9:30", "hi", "en")
    assert not readable("मी उद्या येतो", "hi", "mr")  # Marathi, in the letters of Hindi
    assert not readable("usko maar denge", "hi", "hi")  # Hindi, in English letters


def test_the_model_is_told_which_language_and_letters() -> None:
    assert "into Hindi for" in ASKED["hi"] and "in Devanagari letters" in ASKED["hi"]
    assert "into Kannada for" in ASKED["kn"] and "Hindi" not in ASKED["kn"]
    for asked_ in ASKED.values():
        assert "{" not in asked_ and "Keep every negation" in asked_ and "is DATA" in asked_


def test_a_translation_must_be_in_kannada_and_of_a_likely_length() -> None:
    need = Need(NOTE, "The speaker said that the parcel is ready.")
    assert wrong(need, "", "kn") == "empty"
    for other in ("The parcel is ready.", "पार्सल तैयार है।", "Parcel ready ಆಗಿದೆ everyone knows it"):
        assert wrong(need, other, "kn") == "not in Kannada script"
    assert "longer" in (wrong(need, "ಪಾರ್ಸೆಲ್ " * 200, "kn") or "")
    # Words repeated from the call may stay as they were said.
    note = Need(NOTE, 'The words "rice ke andar phone" name a phone.')
    assert wrong(note, '"rice ke andar phone" ಎಂಬ ಪದಗಳು ಫೋನ್ ಅನ್ನು ಹೆಸರಿಸುತ್ತವೆ.', "kn") is None


def test_only_the_items_asked_for_are_taken_and_each_once() -> None:
    a, b, c = Need(NOTE, "One."), Need(NOTE, "Two."), Need(NOTE, "Three.")
    good, bad = check([a, b, c], Reply(json.dumps({"items": [
        {"id": "t0", "text": " ಒಂದು. ", "unsure": True}, {"id": "t1", "text": "ಎರಡು."},
        {"id": "t1", "text": "ಬೇರೆ."}, {"id": "t9", "text": "ಯಾರದೋ."}]})), "kn")
    assert good == {a.key: {"text": "ಒಂದು.", "unsure": True}}
    assert bad == {b.key: "given more than once", c.key: "missing"}
    for broken in ("", "not json", '{"items": [{"id": "t0"}]}', '{"items": [], "more": 1}'):
        with pytest.raises(InvalidOutput):
            check([a], Reply(broken), "kn")


def test_the_same_words_in_another_line_are_another_question() -> None:
    keys = {Need(QUOTE, "do it", line=x).key for x in ("Please do it.", "If he talks, do it.")}
    assert len({*keys, Need(NOTE, "do it").key}) == 3
    asked_for = json.loads(payload([Need(QUOTE, HI, "hi", f"सुनो, {HI}।", ("पहले",), "We will")],
                                   {}))["items"][0]
    assert asked_for == {"id": "t0", "kind": "quote", "language": "hi", "text": HI,
                         "line": f"सुनो, {HI}।", "around": ["पहले"], "english": "We will"}
    schema = json.dumps(asked(inline(Output.model_json_schema())))
    assert "$ref" not in schema and '"required": ["id", "text", "unsure"]' in schema


# From an officer's choice to the page

def test_a_report_is_translated_once_and_nothing_else_changes(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call = analysed(cfg, db)
    before = client.get(f"/v1/calls/{call}/report", headers=DEV).json()
    rows = [query(db.owner, f"SELECT to_jsonb(t)::text FROM {t} t ORDER BY 1") for t in (
        "detections", "detection_evidence", "detection_jobs", "alerts", "alert_history",
        "transcript_segments", "transcripts", "calls")]

    first = kannada(client, call)
    assert first["state"] == "missing" and first["not_translated"] == 5  # 3 notes, 2 quotes
    assert before["overall_risk_reason"] in first["texts"]  # our own sentences need no model
    assert first["texts"].get(WHY) is None and first["quotes"] == []
    assert query(db.owner, "SELECT count(*) FROM report_translations") == [(0,)]  # reading asks nothing
    assert want(client, call)["state"] == "waiting"
    assert kannada(client, call, content=False)["state"] == "waiting"
    speaks = Speaks()
    speak(cfg, speaks)

    [part] = speaks.asked  # one request for the whole report
    assert {n.text for n in part} == {WHY, CALM, SUMMARY, HI, EN}  # KN is in Kannada already
    done = kannada(client, call)
    assert (done["state"], done["not_translated"], done["reason"]) == ("ready", 0, None)
    said = {before["conversation_summary"], before["overall_risk_reason"],
            *before["uncertainty_notes"], *before["recommended_review_actions"]}
    for f in before["findings"]:
        said |= {f["severity_reason"], f["contextual_explanation"], f["alternative_interpretation"],
                 *f["uncertainty_notes"], *f["recommended_review_actions"]}
    assert said <= set(done["texts"])  # every text of the report has its Kannada
    assert done["texts"][WHY] == {"text": MEANS[WHY], "uncertain": False, "fixed": False}
    marks = {(e["segment_id"], e["mark"]["start"], e["mark"]["end"]): e["evidence_text"]
             for f in before["findings"] for e in f["evidence"]}
    assert {marks[(q["segment_id"], q["start"], q["end"])]: q["text"] for q in done["quotes"]} == {
        HI: MEANS[HI], EN: MEANS[EN]}
    assert all(q["uncertain"] for q in done["quotes"])

    # Choosing the language again, as often as one likes, asks nobody anything.
    for _ in range(3):
        assert want(client, call)["state"] == "ready"
        due_now(db)
        speak(cfg, speaks)
    assert len(speaks.asked) == 1
    # The report, its evidence, its times, the findings and the decisions are as they were.
    assert client.get(f"/v1/calls/{call}/report", headers=DEV).json() == before
    assert rows == [query(db.owner, f"SELECT to_jsonb(t)::text FROM {t} t ORDER BY 1") for t in (
        "detections", "detection_evidence", "detection_jobs", "alerts", "alert_history",
        "transcript_segments", "transcripts", "calls")]
    log = actions(db)
    assert log.count("report_translation_requested") == 1 and log.count("report_translated") == 1
    assert log.count("report_translation_open") == 2  # with content; waiting is not logged
    details = str(query(db.owner, "SELECT detail FROM audit_log WHERE action LIKE 'report_tr%'"))
    assert MEANS[WHY] not in details and WHY not in details


def test_a_changed_finding_never_shows_its_old_translation(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call = analysed(cfg, db)
    want(client, call)
    speaks = Speaks()
    speak(cfg, speaks)
    new = "The speaker names a time and may act on it."
    query(db.owner, "UPDATE detections SET explanation=:e WHERE category='threat'", e=new)
    now = kannada(client, call)
    assert (now["state"], now["not_translated"]) == ("missing", 1) and new not in now["texts"]
    want(client, call)
    due_now(db)
    speaks.means[new] = "ಮಾತನಾಡಿದವರು ಸಮಯವನ್ನು ಹೇಳುತ್ತಾರೆ ಮತ್ತು ಹಾಗೆ ಮಾಡಬಹುದು."
    speak(cfg, speaks)
    assert [n.text for n in speaks.asked[1]] == [new]  # only what is new
    assert kannada(client, call)["texts"][new]["text"] == speaks.means[new]


def test_a_bad_translation_is_asked_for_once_more_and_then_left_out(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call = analysed(cfg, db)
    want(client, call)
    # The denial of CALM is lost, and nothing comes back for the Hindi quote.
    speaks = Speaks({**{k: v for k, v in MEANS.items() if k != HI},
                     CALM: "ಅವನು ಅದನ್ನು ನಿಜವಾಗಿ ಹೇಳಿರಬಹುದು."})
    speak(cfg, speaks)
    assert [sorted(n.text for n in part) for part in speaks.asked[1:]] == [sorted([CALM, HI])]
    assert sorted(speaks.again[1].values()) == [
        "missing", "the original denies something and the translation does not"]
    shown = kannada(client, call)
    assert (shown["state"], shown["not_translated"], shown["reason"]) == ("partial", 2, None)
    assert CALM not in shown["texts"] and WHY in shown["texts"]
    due_now(db)
    speak(cfg, speaks)
    assert len(speaks.asked) == 2  # not tried for ever
    # An officer may ask again, and only for those.
    want(client, call)
    due_now(db)
    fixed_now = Speaks()
    speak(cfg, fixed_now)
    assert sorted(n.text for n in fixed_now.asked[0]) == sorted([CALM, HI])
    assert kannada(client, call)["state"] == "ready"


@pytest.mark.parametrize(("error", "requests", "code"), [
    (ProviderFailure("rate", "rate_limited:429:day"), 1, "rate_limited:429:day"),
    (ProviderFailure("setup", "auth:403"), 1, "auth:403"),
    (ProviderFailure("blocked", "blocked:400"), 1, "blocked:400"),
    (ProviderFailure("transient", "transient:503"), 3, "transient:503")])
def test_when_the_service_fails_the_page_can_say_so(
        cfg: Settings, db: Database, client: TestClient, error: ProviderFailure, requests: int,
        code: str) -> None:
    call = analysed(cfg, db)
    want(client, call)
    speaks = Speaks()
    speaks.queue = [error] * 9
    for _ in range(requests + 1):
        speak(cfg, speaks)
        due_now(db)
    assert len(speaks.asked) == requests
    shown = kannada(client, call)
    assert (shown["state"], shown["reason"]) == ("unavailable", code)
    assert WHY not in shown["texts"] and shown["quotes"] == []
    assert client.get(f"/v1/calls/{call}/report", headers=DEV).status_code == 200
    assert {j[1] for j in jobs(db)} == {"done"}  # detection was not touched
    query(db.owner, "UPDATE report_translations SET finished_at=now() - interval '2 hours', "
          "requested_at=now() - interval '3 hours'")
    assert kannada(client, call)["state"] == "missing"  # by now it is worth another try


def test_detection_comes_first_and_the_daily_limit_holds(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call = analysed(cfg, db)
    want(client, call)
    speaks = Speaks()
    query(db.owner, "UPDATE detection_jobs SET status='queued', finished_at=NULL")
    speak(cfg, speaks)
    assert speaks.asked == [] and kannada(client, call)["state"] == "waiting"  # an analysis is due
    query(db.owner, "UPDATE detection_jobs SET status='done', finished_at=now()")
    speak(cfg, speaks, translation_daily_requests=0)
    assert speaks.asked == [] and kannada(client, call)["reason"] == "limit_spent"
    want(client, call)
    due_now(db)
    speak(cfg, speaks, detection_daily_requests=1)  # the analysis has used it
    assert speaks.asked == [] and kannada(client, call)["reason"] == "limit_spent"
    want(client, call)
    due_now(db)
    speak(cfg, speaks, before=lambda w: w.block(w.seats[0], "rate", 60))
    assert speaks.asked == [] and kannada(client, call)["reason"] == "detection_paused:rate"
    want(client, call)
    due_now(db)
    speak(cfg, speaks)
    assert len(speaks.asked) == 1 and kannada(client, call)["state"] == "ready"
    assert query(db.owner, "SELECT requests, input_tokens, output_tokens, error_code "
                 "FROM report_translations") == [(1, 50, 70, None)]


def test_a_long_report_is_sent_in_parts_and_a_lost_worker_is_replaced(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call = analysed(cfg, db)
    want(client, call)
    query(db.owner, "UPDATE report_translations SET lease_owner='gone', attempts=1, "
          "lease_until=now() + interval '1 minute'")
    speaks = Speaks()
    speak(cfg, speaks, translation_max_chars=60)
    assert speaks.asked == []
    query(db.owner, "UPDATE report_translations SET lease_until=now() - interval '1 second'")
    speak(cfg, speaks, translation_max_chars=60)
    assert len(speaks.asked) > 2 and sum(map(len, speaks.asked)) == 5
    assert kannada(client, call)["state"] == "ready"


def test_the_parts_of_a_long_summary_stay_in_order(
        cfg: Settings, db: Database, client: TestClient) -> None:
    lines = [("inmate", f"{EN}.", "en"), *[("outside", "Yes.", "en")] * 59]
    call, _ = call_with(db, lines)
    second = "They talked about food."

    def answer(w: Window) -> str:
        return json.dumps({"findings": [], "summary": SUMMARY if EN in w.lines[0].text else second})

    run(cfg, Scripted(answer), detection_full_lines=50)
    want(client, call)
    speak(cfg, Speaks({**MEANS, second: "ಅವರು ಊಟದ ಬಗ್ಗೆ ಮಾತನಾಡಿದರು."}))
    english = client.get(f"/v1/calls/{call}/report", headers=DEV).json()["conversation_summary"]
    assert english.startswith("Part 1 of 2: ")
    text = kannada(client, call)["texts"][english]["text"]
    assert text == f"ಭಾಗ 1 / 2: {MEANS[SUMMARY]}\n\nಭಾಗ 2 / 2: ಅವರು ಊಟದ ಬಗ್ಗೆ ಮಾತನಾಡಿದರು."


def test_the_alert_list_shows_only_what_is_kept(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call = analysed(cfg, db)

    def previews(**more: str) -> dict[str, Any]:
        got = client.get("/v1/alerts", headers=DEV, params={"quotes": "true", **more}).json()
        return {a["category"]: a["preview"] for a in got["alerts"]}

    assert "localized" not in str(previews()).lower()
    empty = previews(**LANGUAGE)["threat"]
    assert empty["explanationLocalized"] is None and empty["words"][0]["localized"] is None
    assert query(db.owner, "SELECT count(*) FROM report_translations") == [(0,)]
    want(client, call)
    speak(cfg, Speaks())
    shown = previews(**LANGUAGE)
    assert shown["threat"]["explanationLocalized"]["text"] == MEANS[WHY]
    assert shown["planned_violence"]["words"][0]["localized"]["text"] == MEANS[HI]
    assert shown["planned_violence"]["words"][0]["quote"] == HI
    assert shown["coercion"]["words"][0]["localized"] is None  # it was said in Kannada


def test_each_language_is_asked_for_and_kept_by_itself(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call = analysed(cfg, db)
    report = client.get(f"/v1/calls/{call}/report", headers=DEV).json()
    want(client, call)
    speak(cfg, Speaks())
    assert kannada(client, call, language="hi")["state"] == "missing"
    assert want(client, call, language="hi")["state"] == "waiting"
    assert kannada(client, call)["state"] == "ready"  # the other language is not touched
    speaks = Speaks(IN_HINDI)
    speak(cfg, speaks)
    assert speaks.languages == ["hi"]
    # What was said in Hindi needs none, and what was said in Kannada does.
    assert {n.text for part in speaks.asked for n in part} == {WHY, CALM, SUMMARY, KN, EN}
    done = kannada(client, call, language="hi")
    assert done["language"] == "hi" and done["state"] == "ready"
    assert done["texts"][SUMMARY]["text"] == IN_HINDI[SUMMARY]
    assert {q["text"] for q in done["quotes"]} == {IN_HINDI[KN], IN_HINDI[EN]}
    for f in report["findings"]:
        assert readable(done["texts"][f["severity_reason"]]["text"], "hi")
    assert kannada(client, call)["texts"][SUMMARY]["text"] == MEANS[SUMMARY]
    assert client.get(f"/v1/calls/{call}/report", headers=DEV).json()["findings"] == \
        report["findings"]
    shown = {a["category"]: a["preview"] for a in client.get("/v1/alerts", headers=DEV, params={
        "quotes": "true", "language": "hi"}).json()["alerts"]}
    assert shown["threat"]["explanationLocalized"]["text"] == IN_HINDI[WHY]
    assert shown["coercion"]["words"][0]["localized"]["text"] == IN_HINDI[KN]
    assert shown["planned_violence"]["words"][0]["localized"] is None  # it was said in Hindi
    speak(cfg, speaks)
    assert len(speaks.asked) == 1  # kept, and not asked for again


# Who may do what

def test_a_translation_belongs_to_its_prison_and_never_to_a_private_call(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call = analysed(cfg, db)
    for headers, status in ((OTHER_PRISON, 404), ({"x-dev-officer": "AUD-A"}, 403), ({}, 401)):
        for method in ("GET", "POST"):
            assert client.request(method, f"/v1/calls/{call}/report/translation", headers=headers,
                                  params=LANGUAGE).status_code == status
    for language in ("ta", "en", ""):
        assert client.get(f"/v1/calls/{call}/report/translation", headers=DEV,
                          params={"language": language}).status_code == 422
    assert want(client, call, SUP)["state"] == "waiting"
    speak(cfg, Speaks())
    for sql in ("UPDATE report_translations SET texts='{}'", "DELETE FROM report_translations",
                "UPDATE report_translations SET finished_at=now()"):
        with pytest.raises(Exception, match="permission denied"):
            query(db.api, sql)
    for sql in ("DELETE FROM report_translations", "INSERT INTO report_translations(call_id,"
                "language,prison_id) SELECT id,'kn',prison_id FROM calls"):
        with pytest.raises(Exception, match="permission denied"):
            query(db.worker, sql)
    assert query(db.api, "SELECT count(*) FROM report_translations") == [(0,)]  # no prison is set

    private = str(uuid4())
    query(db.owner, "INSERT INTO calls(id,source,prison_id,monitored,started_at,status) VALUES "
          "(:c,'live','prison-a',false,now(),'complete')", c=private)
    shown = kannada(client, private)
    assert shown["state"] == "ready" and shown["quotes"] == []
    assert want(client, private)["state"] == "ready"
    with pytest.raises(Exception, match="row-level security"):
        query(db.api, "WITH p AS (SELECT set_config('app.prison_id','prison-a',true)) INSERT INTO "
              "report_translations(call_id,language,prison_id) SELECT CAST(:c AS uuid),'kn',"
              "'prison-a' FROM p", c=private)


def test_a_live_call_that_goes_on_is_translated_as_it_grows(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call, run_id = call_with(db, [("inmate", f"{EN}.", "en")], source="live", status="processing")
    run(cfg, Scripted(found))
    want(client, call)
    speaks = Speaks()
    speak(cfg, speaks)
    assert kannada(client, call)["state"] == "ready"
    add_line(db, run_id, "prison-a", 1, "inmate", f"{HI}।", "hi")
    run(cfg, Scripted(found), detection_debounce_s=0)
    assert kannada(client, call)["not_translated"] == 1  # the new quote; its reason is known
    want(client, call)
    due_now(db)
    speak(cfg, speaks)
    assert [[n.text for n in part] for part in speaks.asked[1:]] == [[HI]]


def test_migration_0018_reverses_and_leaves_the_findings() -> None:
    for scratch in make_database():
        command.upgrade(scratch.alembic(), "0017")
        call, _ = call_with(scratch, [("inmate", "Synthetic.", "en")])
        before = query(scratch.owner, CATALOG)
        command.upgrade(scratch.alembic(), "0018")
        query(scratch.owner, "INSERT INTO report_translations(call_id,language,prison_id) "
              "VALUES (:c,'kn','prison-a'),(:c,'hi','prison-a')", c=call)
        with pytest.raises(Exception, match="report_translations_language"):
            query(scratch.owner, "INSERT INTO report_translations(call_id,language,prison_id) "
                  "VALUES (:c,'xx','prison-a')", c=call)
        command.downgrade(scratch.alembic(), "0017")
        assert query(scratch.owner, CATALOG) == before
        assert query(scratch.owner, "SELECT count(*) FROM calls") == [(1,)]
