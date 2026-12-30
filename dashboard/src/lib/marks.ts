// Where a quote stands in its line, and how a line is cut up to show it.
import { SEVERITIES, type CallReport, type Severity } from "@/lib/api/types";
import type { Flag } from "@/lib/waveform";

export interface Mark { start: number; end: number; severity: Severity; findingId: string; category: string; ms: number; /** Missing when only the time of the whole line is known. */ endMs?: number }
export interface Piece { text: string; marks: Mark[]; found: boolean }

/** Cuts a line wherever a quote or a search hit begins or ends. The pieces give the line again. */
export function pieces(text: string, marks: Mark[], find = "", known: { start: number; end: number }[] = []): Piece[] {
  const hits: [number, number][] = known.map((k) => [k.start, k.end]);
  const low = text.toLowerCase();
  // Lower case can change a text's length in a few scripts; then no hit is marked.
  if (!known.length && find && low.length === text.length) for (let at = low.indexOf(find); at !== -1; at = low.indexOf(find, at + find.length)) hits.push([at, at + find.length]);
  const inside = marks.filter((m) => m.start >= 0 && m.start < m.end && m.end <= text.length);
  const cuts = [...new Set([0, text.length, ...inside.flatMap((m) => [m.start, m.end]), ...hits.flat()])].sort((a, b) => a - b);
  return cuts.slice(1).map((end, i) => {
    const start = cuts[i]!;
    return { text: text.slice(start, end), marks: inside.filter((m) => m.start <= start && m.end >= end), found: hits.some(([a, b]) => a <= start && b >= end) };
  });
}
export const worst = <T extends { severity: Severity }>(marks: T[]): T | undefined =>
  [...marks].sort((a, b) => SEVERITIES.indexOf(a.severity) - SEVERITIES.indexOf(b.severity))[0];

/** When the flagged words of a report were said. One called a false alarm is no longer marked. */
export const flagsOf = (report: CallReport | null): Flag[] => (report?.findings ?? []).filter((f) => f.verdict !== "officer_false_alarm")
  .flatMap((f) => f.evidence.map((q) => ({ ms: q.start_time * 1000, endMs: q.end_time * 1000, severity: f.risk_severity, category: f.threat_category, quote: q.evidence_text })));

/** Where playing a quote stops. An estimated time is too rough to cut the sound off. */
export const quoteEnd = (q: { end_time: number; timing: string }) => (q.timing === "estimated" ? undefined : Math.round(q.end_time * 1000));

/** The quotes of a report by the line they are in. One called a false alarm is no longer marked. */
export function marksOf(report: CallReport | null): Map<string, Mark[]> {
  const map = new Map<string, Mark[]>();
  for (const f of report?.findings ?? []) {
    if (f.verdict === "officer_false_alarm") continue;
    for (const q of f.evidence) {
      map.set(q.segment_id, [...(map.get(q.segment_id) ?? []), { ...q.mark, severity: f.risk_severity, findingId: f.finding_id, category: f.threat_category, ms: Math.round(q.start_time * 1000), endMs: quoteEnd(q) }]);
    }
  }
  return map;
}

export interface Spot { findingId: string; ms: number; endMs?: number; left: number; width: number; severity: Severity; quote: string; translation: string | null }
/** One lane for each category, with its quotes placed by time. `left` and `width` are percentages. */
export function lanes(report: CallReport, lengthMs: number): { category: string; spots: Spot[] }[] {
  const found = new Map<string, Spot[]>();
  for (const f of report.findings) {
    if (f.verdict === "officer_false_alarm") continue;
    for (const q of f.evidence) {
      const at = (s: number) => Math.min(100, Math.max(0, lengthMs > 0 ? (s * 100_000) / lengthMs : 0));
      found.set(f.threat_category, [...(found.get(f.threat_category) ?? []), {
        findingId: f.finding_id, ms: Math.round(q.start_time * 1000), endMs: quoteEnd(q), left: at(q.start_time), width: at(q.end_time) - at(q.start_time),
        severity: f.risk_severity, quote: q.evidence_text, translation: q.translated_evidence,
      }]);
    }
  }
  return report.threat_categories.map((c) => ({ category: c.category, spots: (found.get(c.category) ?? []).sort((a, b) => a.ms - b.ms) }));
}
