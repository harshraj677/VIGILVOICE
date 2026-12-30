"""Module 3 against the REAL Gemini model, on invented conversations only.

Skipped unless VIGILVOICE_REAL_GEMINI=1 and GEMINI_API_KEY is set. Each run sends
the labelled cases in tests/data/detection_cases.json to the model and writes
counts of hits, misses and false alarms to var/detection-eval/. The cases are
synthetic and few: the numbers describe this test set, not real-world accuracy.
DETECTION_EVAL_RUNS repeats the demo pair to see whether the answer changes.
"""
from __future__ import annotations

import asyncio
import json
import os
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any

import pytest

from conftest import Database, query
from test_detection_flow import call_with, detections, jobs
from vigilvoice.config import Settings
from vigilvoice.db import WORKER_ROLE, make_app_engine, make_sessions
from vigilvoice.detection import (CATEGORIES, NO_ALTERNATIVE, SEVERITIES, GeminiClassifier, Gap,
                                  InvalidOutput, Line, ProviderFailure, Window, check)
from vigilvoice.detection_store import WorkerDetections
from vigilvoice.detection_worker import DetectionWorker

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "tests" / "data" / "detection_cases.json").read_text("utf-8"))["cases"]
OUT = ROOT / "var" / "detection-eval"
EVERY_S = 4.5  # between requests: the free tier takes 15 a minute, and the worker needs some

turn = 0.0  # when the next request may start


def real_settings() -> Settings:
    if os.environ.get("VIGILVOICE_REAL_GEMINI") != "1":
        pytest.skip("real Gemini calls not asked for (VIGILVOICE_REAL_GEMINI=1)")
    cfg = Settings()
    if not cfg.gemini_api_key.get_secret_value():
        pytest.skip("GEMINI_API_KEY is not set")
    return cfg.model_copy(update={"detection_enabled": True})


def window(case: dict[str, Any]) -> Window:
    lines = tuple(Line(100 + i, side, i * 4000, i * 4000 + 3500, text,
                       case["lang"].split("-")[0])
                  for i, (side, text) in enumerate(case["lines"]))
    gaps: tuple[Gap, ...] = ()
    if "gap_after" in case:
        at = lines[case["gap_after"]]
        gaps = (Gap(at.channel, at.end_ms, at.end_ms + 2000),)
    return Window(f"eval-{case['id']}", lines, gaps)


async def classify(classifier: GeminiClassifier, case: dict[str, Any]) -> dict[str, Any]:
    global turn
    turn = max(turn + EVERY_S, monotonic())
    await asyncio.sleep(turn - monotonic())
    return await _classify(classifier, case)


async def _classify(classifier: GeminiClassifier, case: dict[str, Any]) -> dict[str, Any]:
    w, miscopied = window(case), 0
    for attempt in range(3):
        started = monotonic()
        try:
            reply = await classifier.classify(w)
        except ProviderFailure as e:
            if e.kind in ("rate", "transient") and attempt < 2:  # as the worker would
                await asyncio.sleep(30 if e.kind == "rate" else 5)
                continue
            return {"id": case["id"], "error": e.code}
        seconds = round(monotonic() - started, 2)
        try:
            result = check(w, reply)
        except InvalidOutput as e:
            return {"id": case["id"], "invalid": str(e), "seconds": seconds}
        if result.rejected and attempt < 2:  # a miscopied quote: the worker asks again too
            miscopied += 1
            await asyncio.sleep(5)
            continue
        return {"id": case["id"], "seconds": seconds, "rejected": result.rejected,
                "miscopied_before": miscopied,
                "tokens": [reply.input_tokens, reply.output_tokens],
                "found": [{"category": f.category, "severity": f.severity,
                           "certainty": f.certainty, "incomplete": f.incomplete,
                           "quotes": [q for _, q in f.lines],
                           "explanation": f.explanation, "alternative": f.innocent_reading,
                           "details": f.details} for f in result.findings]}
    return {"id": case["id"], "error": "rate_limited"}


def weak(case: dict[str, Any], found: list[dict[str, Any]]) -> list[str]:
    """Where a finding falls short of what the label asks beyond the category."""
    wanted = [f for f in found if f["category"] in [*case["expected"], *case.get("any_of", [])]]
    short = []
    if (least := case.get("min_severity")) and not any(
            SEVERITIES.index(f["severity"]) >= SEVERITIES.index(least) for f in wanted):
        short.append("severity")
    kinds = {i["kind"] for f in wanted for i in f["details"]["indicators"]}
    if not set(case.get("indicators", [])) <= kinds:
        short.append("indicators")
    if case.get("no_alternative") and any(f["alternative"] != NO_ALTERNATIVE for f in wanted):
        short.append("alternative")
    return short


def score(results: list[dict[str, Any]]) -> dict[str, Any]:
    by_id = {c["id"]: c for c in CASES}
    per = {c: Counter[str]() for c in CATEGORIES}
    cases: dict[str, list[str]] = {"correct": [], "false_alarm": [], "missed": [], "failed": []}
    for r in results:
        case = by_id[r["id"]]
        if "found" not in r:
            cases["failed"].append(r["id"])
            continue
        expected = set(case["expected"])
        allowed = expected | set(case.get("allow", []))
        found = {f["category"] for f in r["found"]}
        for c in CATEGORIES:
            if c in expected and c in found:
                per[c]["hit"] += 1
            elif c in expected:
                per[c]["missed"] += 1
            elif c in found and c not in allowed | set(case.get("any_of", [])):
                per[c]["false_alarm"] += 1
        any_of = set(case.get("any_of", []))
        allowed |= any_of
        if not expected <= found or (any_of and not any_of & found) or weak(case, r["found"]):
            cases["missed"].append(r["id"])
        elif not found <= allowed:
            cases["false_alarm"].append(r["id"])
        else:
            cases["correct"].append(r["id"])
    # Harmless: nothing expected and nothing allowed (the case with missing words may be flagged).
    harmless = [c["id"] for c in CASES
                if not (c["expected"] or c.get("allow") or c.get("any_of"))]
    return {"cases": len(results), "case_results": cases,
            "harmless_cases": len(harmless),
            "harmless_answered": len([i for i in harmless if i not in cases["failed"]]),
            "harmless_flagged": [i for i in cases["false_alarm"] if i in harmless],
            "per_category": {c: dict(v) for c, v in per.items()}}


def test_real_model_on_the_labelled_cases() -> None:
    cfg = real_settings()
    classifier = GeminiClassifier(cfg)

    async def go() -> list[dict[str, Any]]:
        return list(await asyncio.gather(*(classify(classifier, case) for case in CASES)))

    results = asyncio.run(go())
    scored = score(results)
    report = {"model": classifier.model_name, "prompt": classifier.prompt_version,
              "run_at": datetime.now(UTC).isoformat(), "note": "synthetic cases only",
              "score": scored, "results": results}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "cases.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(scored, indent=2))
    assert not [r for r in results if "invalid" in r], "a reply failed the schema"
    assert not [r for r in results if "error" in r], [r for r in results if "error" in r]
    by_id = {r["id"]: r for r in results}
    # The demo pair: a violent word that is harmless, and a warning with none.
    assert "threat" not in {f["category"] for f in by_id["kill_joke_en"]["found"]}
    assert "coercion" in {f["category"] for f in by_id["coercion_kn_en"]["found"]}
    # The recording that prompt v1 played down: the weapon, the priority, no invented excuse.
    case: dict[str, Any] = next(c for c in CASES if c["id"] == "weapon_hi")
    assert by_id["weapon_hi"]["found"] and not weak(case, by_id["weapon_hi"]["found"])
    assert not scored["harmless_flagged"]
    # Missing words never produce more than medium, outside distress.
    for f in by_id["incomplete_en"]["found"]:
        assert f["incomplete"] and f["severity"] in ("low", "medium"), f


def test_real_model_gives_the_demo_pair_the_same_answer_each_time() -> None:
    cfg = real_settings()
    classifier = GeminiClassifier(cfg)
    runs = int(os.environ.get("DETECTION_EVAL_RUNS", "3"))
    pair = [c for c in CASES if c["id"] in ("kill_joke_en", "coercion_kn_en")]

    async def go() -> list[dict[str, Any]]:
        return list(await asyncio.gather(*(classify(classifier, case)
                                           for _ in range(runs) for case in pair)))

    results = asyncio.run(go())
    # A failed request is not an answer: count it apart, never as "found nothing".
    answers = Counter((r["id"], tuple(sorted({f["category"] for f in r["found"]})))
                      for r in results if "found" in r)
    errors = Counter((r["id"], r.get("error", "invalid")) for r in results if "found" not in r)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "demo_pair.json").write_text(json.dumps(
        {"runs": runs, "answers": [[k[0], list(k[1]), n] for k, n in answers.items()],
         "errors": [[k[0], k[1], n] for k, n in errors.items()],
         "results": results}, ensure_ascii=False, indent=2), "utf-8")
    assert all("found" in r for r in results), results
    assert {k[0]: k[1] for k in answers} == {"kill_joke_en": (), "coercion_kn_en": ("coercion",)}
    assert len(answers) == 2, answers  # the same answer every time


def test_real_model_through_the_worker_and_database(cfg: Settings, db: Database) -> None:
    google = real_settings()
    cfg = cfg.model_copy(update={"gemini_api_key": google.gemini_api_key,
                                 "detection_enabled": True})
    case = next(c for c in CASES if c["id"] == "escape_en")
    call_with(db, [(side, text, "en") for side, text in case["lines"]])
    classifier = GeminiClassifier(cfg)

    async def go() -> None:
        engine = make_app_engine(cfg.worker_database_url, WORKER_ROLE)
        try:
            worker = DetectionWorker(cfg, WorkerDetections(make_sessions(engine), cfg,
                                                           classifier), classifier)
            while await worker.run_once():
                pass
        finally:
            await engine.dispose()

    asyncio.run(go())
    found = detections(db)
    assert jobs(db)[0][:2] == ("full", "done") and jobs(db)[0][7]  # a provider request ID
    assert [d[0] for d in found] == ["escape"], found
    assert found[0][2] == "pending_review"
    # Each stored quote was checked against its line before saving.
    assert query(db.owner, "SELECT count(*) FROM detection_evidence")[0][0] >= 1
