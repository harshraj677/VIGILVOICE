"""Module 3: word patterns in several languages, and what they do to a finding.

Every line is invented, except HINDI: an acted recording, as it was transcribed. The Kannada
and Roman lines were not reviewed by a native speaker.
"""
from __future__ import annotations

import json
from itertools import product
from pathlib import Path
from typing import Any

import pytest

from vigilvoice.config import Settings
from vigilvoice.detection import (NO_ALTERNATIVE, SEVERITIES, Checked, Gap, GeminiClassifier,
                                  Line, Reply, Window, check, own_script, severity, strength)
from vigilvoice.threat_cues import armed, cues, patterns, scripts, use_code_words

HINDI = ("ठीक है, ठीक है आज रात आराम से सो ले तू कल तुझे मिलके दिखाऊंगा मैं कौन हूं? तुझे तब पता "
         "चलेगा कि मैं क्या हूं? देसी कट्टा लेके आऊंगा फिर बात करेंगे.")
SHOWN = "कल तुझे मिलके दिखाऊंगा मैं कौन हूं"
WEAPON = "देसी कट्टा लेके आऊंगा"

THREATS = {
    "hindi": (HINDI, WEAPON),
    "hindi, knife": ("कल तुझे दिखाऊंगा मैं कौन हूं, चाकू लेकर आऊंगा।", "चाकू लेकर आऊंगा"),
    "roman hindi": ("Kal tujhe dikhaunga main kaun hoon, desi katta leke aaunga.",
                    "desi katta leke aaunga"),
    "kannada": ("ನಾಳೆ ತೋರಿಸ್ತೀನಿ ನಾನು ಯಾರು ಅಂತ, ಮಚ್ಚು ತಗೊಂಡು ಬರ್ತೀನಿ.", "ಮಚ್ಚು ತಗೊಂಡು ಬರ್ತೀನಿ"),
    "roman kannada": ("Naale torisitini naanu yaaru anta, macchu tagondu bartini.",
                      "macchu tagondu bartini"),
    "english": ("Tomorrow I will show you who I am. I will bring my gun.", "bring my gun"),
    "hindi and english": ("Kal I will show you who I am, gun leke aaunga.", "gun leke aaunga"),
    "kannada and english": ("Tomorrow ತೋರಿಸ್ತೀನಿ ನಾನು ಯಾರು ಅಂತ, gun ತಗೊಂಡು ಬರ್ತೀನಿ.",
                            "gun ತಗೊಂಡು ಬರ್ತೀನಿ"),
    "hindi and kannada": ("कल तुझे दिखाऊंगा मैं कौन हूं, ಮಚ್ಚು ತಗೊಂಡು ಬರ್ತೀನಿ.",
                          "ಮಚ್ಚು ತಗೊಂಡು ಬರ್ತೀನಿ"),
}
NEUTRAL = {
    "rice sack": "कल बाज़ार से चावल का कट्टा लेके आऊंगा।",
    "kitchen": "I will bring a new kitchen knife tomorrow for the vegetables.",
    "film": "Kal film dekhi, hero katta leke aata hai.",
    "court": "The police never sent the gun to the laboratory.",
    "coconuts": "ನಾಳೆ ತೋಟಕ್ಕೆ ಮಚ್ಚು ತಗೊಂಡು ಬರ್ತೀನಿ, ತೆಂಗಿನಕಾಯಿ ಕಡಿಯೋಕೆ.",
    "neck, not knife": "ಅವನ ಕತ್ತಿನ ನೋವು ಜಾಸ್ತಿ ಆಗಿದೆ.",
    "sarcasm": "I'll kill you if you're late again, ha ha.",
    "show a drawing": "कल तुझे मिलके दिखाऊंगी मैंने क्या बनाया है।",
}


def window(*texts: str, **more: Any) -> Window:
    return Window("call", tuple(Line(i, "inmate", i * 5000, i * 5000 + 4000, t, None)
                                for i, t in enumerate(texts, 1)), **more)


def reply(quote: str, category: str = "threat", **more: Any) -> Reply:
    return Reply(json.dumps({"findings": [{
        "evidence": [{"segment_id": "s1", "quote": quote}], "category": category,
        "explanation": "What was said.", "specificity": "some", "immediacy": "days",
        "certainty": "medium", **more}]}, ensure_ascii=False))


NOTHING = Reply('{"findings": []}')


def one(w: Window, r: Reply) -> Checked:
    [f] = check(w, r).findings
    return f


def kinds(f: Checked) -> set[str]:
    return {i["kind"] for i in f.details["indicators"]}


# The patterns

@pytest.mark.parametrize("name", THREATS)
def test_a_weapon_to_be_brought_is_found_with_its_exact_words(name: str) -> None:
    text, words = THREATS[name]
    found = armed(text)
    assert found is not None and words in found.quote and found.quote in text
    assert {c.kind for c in found.cues} & {"intimidation", "harm"}


@pytest.mark.parametrize("name", NEUTRAL)
def test_neutral_talk_is_not_a_weapon_threat(name: str) -> None:
    assert armed(NEUTRAL[name]) is None
    assert check(window(NEUTRAL[name]), NOTHING).findings == []


def test_other_spellings_of_a_word_are_the_same_word() -> None:
    for text in ("देसी कट्टा लेके आऊँगा", "देशी कट्टा लेके आउंगा", "desi katta le ke aaoonga"):
        assert armed(text) is not None, text


def test_every_kind_is_listed_in_every_language() -> None:
    assert set(patterns()) == {"weapon", "use", "harm", "intimidation", "timing", "neutral"}
    assert all(word for listed in patterns().values() for p in listed for word, _ in p)
    assert scripts("gun ತಗೊಂಡು कल") == ["Devanagari", "Kannada", "Latin"]
    assert cues("") == [] and scripts("...") == []


# The recording that prompt v1 explained away

def test_the_weapon_is_kept_though_the_model_left_it_out() -> None:
    f = one(window(HINDI), reply(SHOWN))
    assert f.severity == "high" and {"weapon", "intimidation"} <= kinds(f)
    assert WEAPON in [i["quote"] for i in f.details["indicators"]]
    assert WEAPON in [q for _, q in f.lines]  # evidence, not a note on the side


def test_the_threat_is_no_support_for_a_harmless_reading_of_itself() -> None:
    def said(quote: str) -> Checked:
        return one(window(HINDI, "It is for the play, we rehearse at six."), reply(
            SHOWN, alternatives=[{"segment_id": "s1" if quote in HINDI else "s2",
                                  "quote": quote, "reading": "Theatrical argument."}]))
    for quote in (SHOWN, WEAPON, "देसी कट्टा", "words nobody said"):
        f = said(quote)
        assert (f.innocent_reading, f.details["alternative"]) == (NO_ALTERNATIVE, None), quote
    f = said("It is for the play")  # words in the transcript do support this one
    assert f.innocent_reading == "Theatrical argument."
    assert f.details["alternative"] == {"segmentId": "2", "quote": "It is for the play"}
    assert f.severity == "high"  # shown to the officer, never a reason to lower it


@pytest.mark.parametrize("name", THREATS)
def test_a_missed_combination_is_put_before_a_person(name: str) -> None:
    f = one(window(THREATS[name][0]), NOTHING)
    assert (f.category, f.severity, f.certainty) == ("threat", "medium", "low")
    assert f.details["source"] == "rules" and "weapon" in kinds(f)
    assert all(q in THREATS[name][0] for _, q in f.lines)


def test_the_confrontation_may_be_in_another_line_of_the_same_person() -> None:
    lines = ("कल तुझे मिलके दिखाऊंगा मैं कौन हूं।", "देसी कट्टा लेके आऊंगा।")
    assert {"weapon", "intimidation"} <= kinds(one(window(*lines), NOTHING))
    f = one(window(*lines), reply("कल तुझे मिलके दिखाऊंगा मैं कौन हूं"))
    assert f.severity == "high" and [x.segment_id for x, _ in f.lines] == [1, 2]
    assert check(window(lines[1]), NOTHING).findings == []  # a weapon alone is not enough
    film = window(*lines, "वो फिल्म का डायलॉग था।")
    assert check(film, NOTHING).findings == []


# Severity

def test_only_a_combination_raises_severity() -> None:
    assert strength("threat", {"weapon"}) == "none"
    assert strength("threat", {"targeted_person", "intent_to_harm"}) == "none"
    assert strength("threat", {"weapon", "intimidation"}) == "armed"
    assert strength("threat", {"targeted_person", "intent_to_harm", "condition"}) == "direct"
    assert strength("distress", {"weapon", "intent_to_harm"}) == "none"


def test_doubt_about_the_words_caps_a_threat_and_a_weapon_caps_it_higher() -> None:
    assert severity("threat", "some", "days", "medium", False) == "medium"
    assert severity("threat", "some", "days", "medium", False, strong="direct") == "high"
    assert severity("threat", "some", "days", "medium", False, strong="armed") == "high"
    assert severity("threat", "some", "now", "high", False, strong="armed") == "critical"
    assert severity("threat", "some", "now", "low", False, strong="armed") == "high"
    assert severity("threat", "high", "now", "high", True, strong="direct") == "medium"
    for spec, when, sure, cut in product(("none", "some", "high"), ("none", "days", "now"),
                                         ("low", "medium", "high"), (True, False)):
        plain = severity("threat", spec, when, sure, cut)
        assert SEVERITIES.index(severity("threat", spec, when, sure, cut, strong="armed")) \
            >= SEVERITIES.index(plain)


def test_missing_words_are_still_marked_beside_a_weapon() -> None:
    f = one(window(HINDI, gaps=(Gap("inmate", 9_000, 9_500),)), reply(SHOWN, immediacy="now"))
    assert f.incomplete and f.severity == "high"  # not critical


# Checked words only

def test_an_indicator_with_words_nobody_said_is_left_out() -> None:
    f = one(window("I will show you who I am."), reply("show you who I am", indicators=[
        {"segment_id": "s1", "quote": "with my gun", "kind": "weapon"},
        {"segment_id": "s1", "quote": "show you who I am", "kind": "intimidation"}]))
    assert kinds(f) == {"intimidation"} and f.severity == "medium"


def test_rules_add_nothing_to_findings_that_are_not_about_violence() -> None:
    f = one(window(HINDI), reply("आराम से सो ले", category="distress"))
    assert "weapon" not in kinds(f)


def test_a_letter_from_another_script_is_put_right_and_nothing_else_is() -> None:
    said = "ಅವನಿಗೆ ಹೇಳು, statement ಕೊಟ್ರೆ ಸರಿ ಇರಲ್ಲ."
    copied = said.replace("\u0cc1", "\u09c1")  # a Bengali vowel sign, as Gemini wrote it
    assert copied != said and own_script(copied) == said
    f = one(window(said), reply(copied, category="coercion"))
    assert [q for _, q in f.lines] == [said]  # stored as the transcript has it
    for other in ("ಅವನಿಗೆ ಹೇಳಿ", "ಅವಳಿಗೆ ಹೇಳು"):  # another vowel sign, another letter
        assert check(window(said), reply(other, category="coercion")).rejected == 1
    mixed = "कल मिल, ಮಚ್ಚು ತರ್ತೀನಿ, gun"
    assert own_script(mixed) == mixed  # whole words in two scripts stay as they are


@pytest.mark.parametrize("line, wrote, said", [  # the first three as Gemini wrote them
    ("सुरेश को बोल देना, बाहर आते ही उसका हाथ तोड़ दूँगा, कसम से।",
     "Suresh ko bol dena, bahar aate hi uska hath tod dunga, kasam se.",
     "सुरेश को बोल देना, बाहर आते ही उसका हाथ तोड़ दूँगा, कसम से"),
    ("ಅವನಿಗೆ ಹೇಳು, statement ಕೊಟ್ರೆ ಸರಿ ಇರಲ್ಲ.", "statement kotre sari iralla", "statement ಕೊಟ್ರೆ ಸರಿ ಇರಲ್ಲ"),
    ("ಅವನ ಮನೆಯವರಿಗೂ ಗೊತ್ತಾಗ್ಲಿ.", "Avana maneyavarigu gottagli", "ಅವನ ಮನೆಯವರಿಗೂ ಗೊತ್ತಾಗ್ಲಿ"),
    ("मैं उसका हाथ नहीं तोड़ूँगा, कसम से।", "uska hath nahi todunga", "उसका हाथ नहीं तोड़ूँगा")])
def test_a_quote_in_roman_letters_becomes_the_words_of_the_line(line: str, wrote: str, said: str) -> None:
    f = one(window(line), reply(wrote))
    assert [q for _, q in f.lines] == [said] and said in line


@pytest.mark.parametrize("line, wrote", [
    ("माँ की तबीयत कैसी है?", "I will kill you tomorrow"), ("कल सुबह दस बजे कोर्ट में हाज़िर होना है", "khatam kar dunga"),
    ("कल मैं बाज़ार से आलू और चीनी ला दूँगा माँ", "goli maar dunga"), ("रवि को बोलो", "Ravi"),  # too short to know
    ("Suresh ko bol dena", "Suresh ko mar dena")])  # a line in Roman letters is quoted exactly
def test_words_that_the_line_does_not_say_are_still_refused(line: str, wrote: str) -> None:
    assert check(window(line), reply(wrote)).rejected == 1


# What is sent

def test_hints_are_sent_as_data_and_only_when_there_are_any() -> None:
    sent = json.loads(window(HINDI).payload())
    assert "weapon" in {h["kind"] for h in sent["hints"]}
    assert all(h["words"] in HINDI and h["id"] == "s1" for h in sent["hints"])
    assert "hints" not in json.loads(window("How is mother?").payload())


def test_a_prison_s_own_code_words_are_hints_with_their_meaning(tmp_path: Path) -> None:
    line = "The blue soap comes on Friday."
    listed = tmp_path / "words.json"
    listed.write_text(json.dumps({"blue soap": "a mobile phone"}), "utf-8")
    try:
        use_code_words(str(listed))
        assert json.loads(window(line).payload())["hints"] == [
            {"id": "s1", "kind": "code_word", "words": "blue soap", "meaning": "a mobile phone"}]
        assert armed(line) is None
        # Alone it makes no finding: the model, and then a person, decide what it means.
        assert not check(window(line), Reply('{"findings": []}')).findings
        for wrong in ('["blue soap"]', '{"blue soap": ""}', '{"!": "x"}'):
            listed.write_text(wrong, "utf-8")
            with pytest.raises(ValueError):
                use_code_words(str(listed))
    finally:
        use_code_words("")
    assert "hints" not in json.loads(window(line).payload())


def test_the_schema_asks_for_every_field_and_uses_no_limits_google_refuses() -> None:
    schemas = GeminiClassifier(Settings(_env_file=None, gemini_api_key="fake")).schemas  # type: ignore[call-arg, arg-type]
    seen = 0

    def walk(node: Any) -> None:
        nonlocal seen
        if isinstance(node, list):
            for x in node:
                walk(x)
        elif isinstance(node, dict):
            if isinstance(node.get("properties"), dict):
                seen += 1
                assert node["required"] == list(node["properties"])
            assert not {"maxLength", "minItems", "maxItems", "$ref"} & set(node)
            for x in node.values():
                walk(x)
    for schema in schemas.values():  # a window of a live call, and a whole transcript
        seen = 0
        walk(schema)
        assert seen == 5  # output, finding, evidence, indicator, alternative
