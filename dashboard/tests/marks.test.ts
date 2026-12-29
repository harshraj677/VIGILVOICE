import { describe, expect, it } from "vitest";
import type { CallReport, ReportFinding, ReportQuote, Severity } from "@/lib/api/types";
import { lanes, marksOf, pieces, quoteEnd, worst, type Mark } from "@/lib/marks";

const mark = (start: number, end: number, severity: Severity = "high", findingId = "f"): Mark => ({ start, end, severity, findingId, category: "threat", ms: 0 });
const quote = (q: Partial<ReportQuote>): ReportQuote => ({ segment_id: "1", evidence_text: "x", language: "en", translated_evidence: null, translation_uncertain: false, speaker_id: null, start_time: 2, end_time: 3, timing: "word", mark: { start: 0, end: 1 }, ...q });
const finding = (f: Partial<ReportFinding>): ReportFinding => ({
  finding_id: "f", alert_id: null, review_status: "open", assigned_officer: null, verdict: "not_verified", threat_category: "threat", risk_severity: "high",
  severity_reason: "", explicitness: null, specificity: "none", immediacy: "none", certainty: "medium", mentioned_target: null, time_reference: null,
  evidence: [quote({})], context_before: [], context_after: [], contextual_explanation: "", alternative_interpretation: "", uncertainty_notes: [], recommended_review_actions: [], ...f,
});
const report = (findings: ReportFinding[], threat_categories: CallReport["threat_categories"] = []) => ({ findings, threat_categories }) as CallReport;

describe("a quote in its line", () => {
  it("is cut out exactly, and the pieces give the line again", () => {
    const text = "Listen. My friends will break his legs, tell him.";
    const said = "My friends will break his legs";
    const start = text.indexOf(said);
    const out = pieces(text, [mark(start, start + said.length)]);
    expect(out.map((p) => p.text).join("")).toBe(text);
    expect(out.filter((p) => p.marks.length).map((p) => p.text)).toEqual([said]);
  });
  it("keeps Kannada and Hindi letters whole", () => {
    const text = "ಅವನಿಗೆ ಹೇಳು, statement ಕೊಟ್ರೆ ಸರಿ ಇರಲ್ಲ.";
    const said = "statement ಕೊಟ್ರೆ ಸರಿ ಇರಲ್ಲ";
    const at = text.indexOf(said);
    expect(pieces(text, [mark(at, at + said.length)]).find((p) => p.marks.length)!.text).toBe(said);
  });
  it("shows two overlapping findings and a search hit together", () => {
    const out = pieces("abcdefghij", [mark(1, 6, "medium", "a"), mark(4, 9, "critical", "b")], "ef");
    expect(out.map((p) => p.text).join("")).toBe("abcdefghij");
    expect(out.find((p) => p.found)!.marks.map((m) => m.findingId)).toEqual(["a", "b"]);
    expect(worst(out.find((p) => p.found)!.marks)!.severity).toBe("critical");
  });
  it("ignores a place outside the line", () => {
    expect(pieces("abc", [mark(2, 9), mark(-1, 2), mark(1, 1)]).flatMap((p) => p.marks)).toEqual([]);
    expect(pieces("", [])).toEqual([]);
  });
});

describe("a report on the page", () => {
  it("marks the quotes, but not one that an officer called a false alarm", () => {
    const marks = marksOf(report([finding({}), finding({ finding_id: "g", threat_category: "abuse", risk_severity: "low" }), finding({ finding_id: "h", verdict: "officer_false_alarm" })]));
    expect(marks.get("1")!.map((m) => [m.findingId, m.ms])).toEqual([["f", 2000], ["g", 2000]]);
  });
  it("places each quote by time, in the lane of its category", () => {
    const r = report([finding({ evidence: [quote({ start_time: 8, end_time: 9 }), quote({ start_time: 2, end_time: 4 })] })], [{ category: "threat", findings: 1, highest_severity: "high" }]);
    expect(lanes(r, 10_000)).toMatchObject([{ category: "threat", spots: [{ left: 20, width: 20, ms: 2000 }, { left: 80, width: 10 }] }]);
    expect(lanes(r, 5_000)[0]!.spots[1]).toMatchObject({ left: 100, width: 0 }); // never outside the track
  });
});

describe("where a search and a quote end", () => {
  it("marks what the server found, in any script", () => {
    const text = "😀 ರವಿಗೆ ಹೇಳು";
    const cut = pieces(text, [], "", [{ start: 3, end: 8 }]);
    expect(cut.filter((p) => p.found).map((p) => p.text)).toEqual(["ರವಿಗೆ"]);
    expect(cut.map((p) => p.text).join("")).toBe(text);
  });
  it("stops the sound at the end of a quote only when that time is known", () => {
    expect(quoteEnd({ end_time: 4.2, timing: "word" })).toBe(4200);
    expect(quoteEnd({ end_time: 4.2, timing: "estimated" })).toBeUndefined();
  });
});
