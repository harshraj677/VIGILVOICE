"""Module 3 against the REAL Gemini model, on invented conversations only.

Skipped unless VIGILVOICE_REAL_GEMINI=1 and GEMINI_API_KEY is set. Each run sends
the labelled cases in tests/data/detection_cases.json to the model and writes
misses, false alarms and how good the evidence is, also by language, to var/detection-eval/. The cases are
synthetic and few: the numbers describe this test set, not real-world accuracy.
DETECTION_MODEL chooses another model. DETECTION_EVAL_NAME names a run: the same name goes on
where it stopped. DETECTION_EVAL_SMALL=1 asks 12 of them, with
every category. DETECTION_EVAL_RUNS repeats the demo pair to see whether the answer changes.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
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
from vigilvoice.detection import (CATEGORIES, NO_ALTERNATIVE, SEVERITIES, Classifier, Gap,
                                  GeminiClassifier, InvalidOutput, Line, ProviderFailure, Window, check)
from vigilvoice.detection_store import WorkerDetections
from vigilvoice.detection_worker import DetectionWorker

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "tests" / "data" / "detection_cases.json").read_text("utf-8"))["cases"]
OUT = ROOT / "var" / "detection-eval"
GAP_S = float(os.environ.get("DETECTION_EVAL_GAP_S", "4.5"))  # 13 requests a minute
SIDES = os.environ.get("DETECTION_EVAL_SIDES") != "unknown"  # an upload does not show them
# A dozen conversations for a small allowance: every category once, then ones that must not be
# flagged. DETECTION_EVAL_SMALL=1 asks only these, so at most 36 requests with every retry.
SMALL = ("threat_hi", "abuse_kn", "coercion_kn_en", "planned_hi", "escape_kn",
         "prohibited_hinglish", "distress_en", "two_kinds_en", "kill_joke_en", "film_plot_hi",
         "negated_kn", "incomplete_en")
TRIES = 3  # Google answers 503 when it is busy. Each try counts against the day's allowance


def real_settings() -> Settings:
    if os.environ.get("VIGILVOICE_REAL_GEMINI") != "1":
        pytest.skip("real Gemini calls not asked for (VIGILVOICE_REAL_GEMINI=1)")
    cfg = Settings()
    if not cfg.gemini_api_key.get_secret_value():
        pytest.skip("GEMINI_API_KEY is not set")
    return cfg.model_copy(update={"detection_enabled": True})


def window(case: dict[str, Any]) -> Window:
    lines = tuple(Line(100 + i, side if SIDES else "unknown", i * 4000, i * 4000 + 3500, text,
                       case["lang"].split("-")[0])
                  for i, (side, text) in enumerate(case["lines"]))
    gaps: tuple[Gap, ...] = ()
    if "gap_after" in case:
        at = lines[case["gap_after"]]
        gaps = (Gap(at.channel, at.end_ms, at.end_ms + 2000),)
    return Window(f"eval-{case['id']}", lines, gaps, full=True)


async def classify(classifier: Classifier, case: dict[str, Any]) -> dict[str, Any]:
    w = window(case)
    failures: list[str] = []
    miscopied = 0
    while True:
        started = monotonic()
        try:
            reply = await classifier.classify(w)
        except ProviderFailure as e:
            failures.append(e.code)
            if e.code.endswith(":day") or e.kind not in ("rate", "transient") \
                    or len(failures) >= TRIES:
                return {"id": case["id"], "error": e.code, "failures": failures}
            await asyncio.sleep((30 if e.kind == "rate" else 6) * len(failures))
            continue
        seconds = round(monotonic() - started, 2)
        try:
            result = check(w, reply)
        except InvalidOutput as e:
            return {"id": case["id"], "invalid": str(e), "seconds": seconds}
        if result.rejected and miscopied < 2:  # a miscopied quote: the worker asks again too
            miscopied += 1
            await asyncio.sleep(5)
            continue
        return {"id": case["id"], "seconds": seconds, "rejected": result.rejected,
                "failures": failures, "miscopied_before": miscopied,
                "tokens": [reply.input_tokens, reply.output_tokens],
                "summary": result.summary, "limits": result.limits,
                "found": [{"category": f.category, "severity": f.severity,
                           "certainty": f.certainty, "incomplete": f.incomplete,
                           "explicitness": f.explicitness, "specificity": f.specificity,
                           "immediacy": f.immediacy, "target": f.target,
                           "time_reference": f.time_reference,
                           "lines": [p.line.segment_id - 100 for p in f.proofs],
                           "quotes": [p.quote for p in f.proofs],
                           "translations": [p.translation for p in f.proofs],
                           "unsure": [p.translation_unsure for p in f.proofs],
                           "explanation": f.explanation, "alternative": f.innocent_reading,
                           "uncertainty": f.uncertainty, "review_steps": f.review_steps,
                           "details": f.details}
                          for f in result.findings]}


async def classify_all(classifier: Classifier, cases: list[dict[str, Any]],
                       keep: Path | None = None) -> list[dict[str, Any]]:
    """Begin one request every GAP_S seconds. With `keep`, each answer is written down as it
    comes and is not asked for again. Everything stops when the day's allowance is spent."""
    done = {} if keep is None or not keep.exists() else {
        r["id"]: r for r in map(json.loads, keep.read_text("utf-8").splitlines())}
    spent = asyncio.Event()

    async def one(turn: int, case: dict[str, Any]) -> dict[str, Any]:
        await asyncio.sleep(turn * GAP_S)
        if spent.is_set():
            return {"id": case["id"], "error": "not asked: the day's allowance is spent"}
        r = await classify(classifier, case)
        if str(r.get("error", "")).endswith(":day"):
            spent.set()
        elif keep is not None and "error" not in r:
            with keep.open("a", encoding="utf-8") as f:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        return r

    left = [c for c in cases if c["id"] not in done]
    new = await asyncio.gather(*(one(i, c) for i, c in enumerate(left)))
    return [*done.values(), *new]


def judge(case: dict[str, Any], found: set[str]) -> tuple[set[str], set[str]]:
    """The categories missed, and the ones flagged without cause."""
    either = set(case.get("any_of", []))
    missed = set(case["expected"]) - found
    if either and not either & found:
        missed.add("/".join(sorted(either)))
    return missed, found - set(case["expected"]) - either - set(case.get("allow", []))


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
    groups: dict[str, Counter[str]] = {}
    per = {c: Counter[str]() for c in CATEGORIES}
    lists: dict[str, list[str]] = {"missed": [], "wrong_category": [], "false_alarm": [],
                                   "weak": [], "failed": []}
    evidence: Counter[str] = Counter()
    for r in results:
        case = by_id[r["id"]]
        concern = bool(case["expected"] or case.get("any_of"))
        harmless = not concern and not case.get("allow")
        kinds = ("all", f"language {case['lang']}", f"set {case['set']}")
        if "found" not in r:
            lists["failed"].append(r["id"])
            for k in kinds:
                groups.setdefault(k, Counter())["failed"] += 1
            continue
        found = {f["category"] for f in r["found"]}
        missed, extra = judge(case, found)
        for c in CATEGORIES:
            per[c]["hit"] += c in found and c in {*case["expected"], *case.get("any_of", [])}
            per[c]["missed"] += c in missed
            per[c]["unlabelled"] += c in extra
        for k in kinds:
            g = groups.setdefault(k, Counter())
            g["answered"] += 1
            g["concerning"] += concern
            g["harmless"] += harmless
            g["concerning_not_flagged"] += concern and not found
            g["harmless_flagged"] += harmless and bool(found)
            g["exact"] += not missed and not extra
        if short := weak(case, r["found"]):
            lists["weak"].append(f"{r['id']}: {', '.join(short)}")
        if missed:
            lists["missed"].append(f"{r['id']}: {', '.join(sorted(missed))}")
        if extra:
            lists["false_alarm" if harmless else "wrong_category"].append(
                f"{r['id']}: {', '.join(sorted(extra))}")
        evidence["rejected_findings"] += r["rejected"]
        evidence["summaries_missing"] += not r["summary"]
        if not SIDES:
            said = " ".join(str(x) for x in (r["summary"], r["limits"], *(
                f[k] for f in r["found"] for k in ("explanation", "alternative", "uncertainty"))))
            evidence["texts_guessing_a_side"] += bool(re.search(
                r"\b(prisoner|inmate|caller|outside party)\b", said, re.IGNORECASE))
        for f in r["found"] if case.get("evidence") else []:
            evidence["findings"] += 1
            evidence["only_labelled_lines"] += set(f["lines"]) <= set(case["evidence"])
            evidence["some_labelled_line"] += bool(set(f["lines"]) & set(case["evidence"]))
            for quote, text in zip(f["quotes"], f["translations"], strict=True):
                evidence["quotes"] += 1
                if case["lang"] != "en":
                    evidence["foreign_quotes"] += 1
                    evidence["foreign_quotes_translated"] += text is not None
    return {"groups": {k: dict(v) for k, v in sorted(groups.items())}, "lists": lists,
            "per_category": {c: dict(v) for c, v in per.items()}, "evidence": dict(evidence),
            "provider_failures": dict(Counter(x for r in results for x in r.get("failures", [])))}


def test_the_small_set_has_every_category() -> None:
    small = [c for c in CASES if c["id"] in SMALL]
    assert len(small) == len(SMALL) == 12
    assert {x for c in small for x in c["expected"]} == set(CATEGORIES)
    assert {c["lang"][:2] for c in small} == {"en", "hi", "kn"}


def test_real_model_on_the_labelled_cases() -> None:
    cfg = real_settings()
    classifier = GeminiClassifier(cfg)
    OUT.mkdir(parents=True, exist_ok=True)
    name = os.environ.get("DETECTION_EVAL_NAME", f"{datetime.now(UTC):%m%d-%H%M%S}")
    name = f"{classifier.model_name}-{classifier.prompt_version}-{name}"
    cases = [c for c in CASES if c["id"] in SMALL] if os.environ.get(
        "DETECTION_EVAL_SMALL") == "1" else CASES
    results = asyncio.run(classify_all(classifier, cases, OUT / f"{name}.jsonl"))
    scored = score(results)
    report = {"model": classifier.model_name, "prompt": classifier.prompt_version,
              "sides_known": SIDES,
              "run_at": datetime.now(UTC).isoformat(), "note": "synthetic cases only",
              "score": scored, "results": results}
    (OUT / f"{name}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print(name, json.dumps(scored, indent=1, ensure_ascii=False))
    assert not [r for r in results if "invalid" in r], "a reply failed the schema"
    assert not [r for r in results if "error" in r], [r for r in results if "error" in r]
    by_id = {r["id"]: r for r in results}
    # The demo pair: a violent word that is harmless, and a warning with none.
    assert "threat" not in {f["category"] for f in by_id["kill_joke_en"]["found"]}
    assert "coercion" in {f["category"] for f in by_id["coercion_kn_en"]["found"]}
    # The recording that prompt v1 played down: the weapon, the priority, no invented excuse.
    case: dict[str, Any] = next(c for c in CASES if c["id"] == "weapon_hi")
    if "weapon_hi" in by_id:  # not in the small set
        assert by_id["weapon_hi"]["found"] and not weak(case, by_id["weapon_hi"]["found"])
    assert not scored["lists"]["false_alarm"]
    # Missing words never produce more than medium, outside distress.
    for f in by_id["incomplete_en"]["found"]:
        assert f["incomplete"] and f["severity"] in ("low", "medium"), f


def test_real_model_gives_the_demo_pair_the_same_answer_each_time() -> None:
    cfg = real_settings()
    classifier = GeminiClassifier(cfg)
    runs = int(os.environ.get("DETECTION_EVAL_RUNS", "3"))
    pair = [c for c in CASES if c["id"] in ("kill_joke_en", "coercion_kn_en")]

    results = asyncio.run(classify_all(classifier, pair * runs))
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
