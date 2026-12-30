"""The REAL model translates into Kannada and Hindi. Sends invented text to Google, 2 to 4
requests.

    VIGILVOICE_REAL_GEMINI=1 .venv/bin/python -m pytest -s tests/test_translation_real.py

It checks what a program can check and writes every pair to var/detection-eval/ for a person
who speaks both languages. Passing does not mean that a translation is right.
"""
from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

import pytest
from test_detection_real import OUT, real_settings
from vigilvoice.translation import NOTE, QUOTE, GeminiTranslator, Need, check, readable

NEEDS = [
    Need(NOTE, "The speaker says that he will not hurt anyone. This does not look like a threat."),
    Need(NOTE, "The words may be a warning to a witness, but it is unclear who is meant."),
    Need(NOTE, "It could be a joke: the other speaker laughs and changes the subject at 2:15."),
    Need(NOTE, "Listen again to the line at 0:42, where a name may be misheard."),
    Need(QUOTE, "don't go near his house", "en", "Listen, don't go near his house.",
         ("He is angry.", "All right, I won't.")),
    Need(QUOTE, "it would be a pity if something happened to your shop", "en",
         "You know, it would be a pity if something happened to your shop.",
         ("So you will talk to the police?", "What do you mean?")),
    Need(QUOTE, "उसको मत मारना, बस बात करना", "hi", "भाई, उसको मत मारना, बस बात करना।", (),
         "Do not hit him, just talk"),
    Need(QUOTE, "गवाही दी तो ठीक नहीं होगा", "hi", "उसको बोल देना, गवाही दी तो ठीक नहीं होगा।", (),
         "It will not go well if he gives evidence"),
    Need(QUOTE, "I can't breathe properly, please call someone", "en",
         "I can't breathe properly, please call someone.")]


@pytest.mark.parametrize("language", ["kn", "hi"])
def test_the_real_model_keeps_denials_doubts_and_numbers(language: str) -> None:
    translator = GeminiTranslator(real_settings())
    needs = [n for n in NEEDS if not readable(n.text, language, n.language)]

    async def go() -> tuple[dict[str, dict[str, object]], dict[str, str], dict[str, str]]:
        good, bad = check(needs, await translator.translate(needs, {}, language), language)
        first = dict(bad)
        if bad:  # as the worker does
            rest = [n for n in needs if n.key in bad]
            more, bad = check(rest, await translator.translate(rest, bad, language), language)
            good |= more
        return good, first, bad

    good, first, bad = asyncio.run(go())
    OUT.mkdir(parents=True, exist_ok=True)
    rows = [{"kind": n.kind, "original": n.text, "translation": good.get(n.key),
             "refused_first": first.get(n.key), "refused": bad.get(n.key)} for n in needs]
    path = OUT / f"translation-{language}-{translator.model_name}-{datetime.now(UTC):%m%d-%H%M%S}.json"
    path.write_text(json.dumps({"model": translator.model_name, "prompt": translator.prompt_version,
                                "note": "invented text; not checked by a speaker", "rows": rows},
                               ensure_ascii=False, indent=1), "utf-8")
    print(f"\n{path}")
    for row in rows:
        print(json.dumps(row, ensure_ascii=False))
    assert not bad
