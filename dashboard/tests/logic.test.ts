import { describe, expect, it } from "vitest";
import { toError, withQuery } from "@/lib/api/client";
import type { Alert, LiveEvent, Line, Monitoring } from "@/lib/api/types";
import { istDay, monitoringView, position, timeSpan } from "@/lib/format";
import { EventGate, addLine, bringsWords, noticesAfter, retryDelay, sounds, type Notice } from "@/lib/live-core";
import { alertRules, incidentRules, mayOpen } from "@/lib/rules";
import { rowsOf } from "@/lib/stats";

const event = (e: Partial<LiveEvent>): LiveEvent => ({ type: "alert.created", eventId: 1, alertId: "a", callId: "c", category: "threat", severity: "high", status: "open", ...e });

describe("live events", () => {
  it("accepts a stored event once and remembers where to resume", () => {
    const gate = new EventGate();
    expect(gate.accept({ type: "hello", eventId: 40 })).toBe(true);
    expect(gate.accept(event({ eventId: 41 }))).toBe(true);
    expect(gate.accept(event({ eventId: 41 }))).toBe(false);
    expect(gate.accept({ type: "transcript.partial" })).toBe(true);
    expect(gate.last).toBe(41);
    gate.accept({ type: "hello", eventId: 41 });
    expect(gate.last).toBe(41);
  });
  it("shows a banner for urgent alerts only, critical first, until someone takes them", () => {
    let n: Notice[] = noticesAfter([], event({}));
    expect(n).toHaveLength(1);
    expect(noticesAfter(n, event({ alertId: "m", severity: "medium" }))).toHaveLength(1);
    n = noticesAfter(n, event({ alertId: "b", severity: "critical" }));
    n = noticesAfter(n, event({ alertId: "d" }));
    expect(n[0]!.alertId).toBe("b");
    expect(noticesAfter(n, event({ type: "alert.acknowledged", alertId: "b", severity: "critical", status: "acknowledged" })).map((x) => x.alertId)).not.toContain("b");
  });
  it("does not bring back a hidden banner when the alert is assigned", () => {
    expect(noticesAfter([], event({ type: "alert.assigned", change: "assigned" }))).toHaveLength(0);
    expect(noticesAfter([], event({ type: "alert.updated", change: "severity_raised" }))).toHaveLength(1);
  });
  it("sounds for new or raised urgent alerts only", () => {
    expect(sounds(event({}))).toBe(true);
    expect(sounds(event({ severity: "low" }))).toBe(false);
    expect(sounds(event({ type: "alert.assigned" }))).toBe(false);
  });
  it("fetches the words for an urgent finding, and again when more are quoted", () => {
    const found = { detectionId: "d" };
    expect(bringsWords(event(found))).toBe(true);
    expect(bringsWords(event({ ...found, type: "alert.updated", change: "evidence_added" }))).toBe(true);
    expect(bringsWords(event({ ...found, type: "alert.assigned" }))).toBe(false);
    expect(bringsWords(event({ ...found, severity: "low" }))).toBe(false);
    expect(bringsWords(event({}))).toBe(false); // the help button quotes nothing
  });
  it("keeps the words on a banner when its alert changes, and never brings a hidden one back", () => {
    const preview = { quote: "q" } as Notice["preview"];
    const n = noticesAfter([], event({})).map((x) => ({ ...x, preview }));
    expect(noticesAfter(n, event({ type: "alert.updated", change: "evidence_added" }))[0]!.preview).toBe(preview);
    expect(noticesAfter([], event({ type: "alert.updated", change: "evidence_added" }))).toHaveLength(0);
  });
  it("says when words were said, and when that is only an estimate", () => {
    expect(timeSpan({ startMs: 3000, endMs: 5000, timing: "word" })).toBe(`${position(3000)} to ${position(5000)}`);
    expect(timeSpan({ startMs: 3000, endMs: 3200, timing: "estimated" })).toBe(`≈ ${position(3000)}`);
  });
  it("waits longer each time, up to a limit", () => {
    expect(retryDelay(0, 0.5)).toBe(1000);
    expect(retryDelay(3, 0.5)).toBe(8000);
    expect(retryDelay(50, 1)).toBeLessThanOrEqual(37_500);
  });
  it("adds each line once, by time", () => {
    const line = (id: string, startMs: number): Line => ({ id, index: 0, startMs, endMs: startMs, channel: null, language: null, text: id });
    expect([line("b", 20), line("a", 10), line("b", 20)].reduce(addLine, [] as Line[]).map((l) => l.id)).toEqual(["a", "b"]);
  });
});

describe("monitoring", () => {
  it("never calls anything monitored unless the backend confirms it", () => {
    for (const monitoring of ["private", "failed", "ended", "pending", "unmonitored"] as Monitoring[]) {
      const view = monitoringView({ monitoring, missingAudio: [] });
      expect(view.label).not.toBe("Monitored");
      expect(view.tone).not.toBe("good");
    }
    expect(monitoringView({ monitoring: "monitored", missingAudio: [] }).tone).toBe("good");
    expect(monitoringView({ monitoring: "monitored", missingAudio: ["inmate"] }).label).toBe("Partly captured");
  });
});

describe("what an officer is offered", () => {
  const a = (status: Alert["status"], assignedTo: string | null = "me") => ({ status, assignedTo });
  const monitor = { id: "me", role: "monitor" } as const;
  const supervisor = { id: "sup", role: "supervisor" } as const;
  it("follows the alert's state", () => {
    expect(alertRules(a("open", null), monitor).acknowledge).toEqual({ show: true, blocked: null });
    expect(alertRules(a("open", null), monitor).decide.show).toBe(false);
    expect(alertRules(a("open", null), monitor).incident.show).toBe(false);
    expect(alertRules(a("under_review"), monitor).decide.blocked).toBeNull();
    expect(alertRules(a("under_review"), supervisor).decide.blocked).toBeTruthy();
    expect(alertRules(a("escalated"), monitor).decide.blocked).toBeTruthy();
    expect(alertRules(a("escalated"), supervisor).decide.blocked).toBeNull();
    expect(alertRules(a("resolved"), supervisor).note.show).toBe(false);
  });
  it("offers and lets the backend decide when development sign-in hides the role", () => {
    const unknown = { id: null, role: null };
    expect(alertRules(a("escalated"), unknown).decide.blocked).toBeNull();
    expect(incidentRules({ status: "resolved", assignedTo: "x" }, unknown).reopen).toEqual({ show: true, blocked: null });
  });
  it("keeps closing and reassigning an incident for supervisors", () => {
    expect(incidentRules({ status: "in_progress", assignedTo: "me" }, monitor).close.blocked).toBeTruthy();
    expect(incidentRules({ status: "in_progress", assignedTo: "me" }, monitor).resolve.blocked).toBeNull();
    expect(incidentRules({ status: "closed", assignedTo: "sup" }, supervisor).edit.show).toBe(false);
  });
});

describe("reports", () => {
  it("uses the calendar day in India", () => {
    expect(istDay("2026-12-28T18:29:59Z")).toBe("2026-12-28");
    expect(istDay("2026-12-28T18:30:00Z")).toBe("2026-12-29");
  });
  it("shows the backend's counts, with zeros it was asked for", () => {
    expect(rowsOf({ high: 2, odd: 1 }, (x) => x, ["high", "low"]).map((c) => [c.key, c.count])).toEqual([["high", 2], ["low", 0], ["odd", 1]]);
    expect(rowsOf({ a: 1, b: 3 }, (x) => x).map((c) => c.key)).toEqual(["b", "a"]);
  });
});

describe("pages by role", () => {
  it("follows the access table", () => {
    const pages = ["/", "/live", "/alerts", "/reports", "/audit", "/admin"];
    const open = (role: "monitor" | "supervisor" | "auditor" | "admin") => pages.filter((p) => mayOpen(p, role));
    expect(open("monitor")).toEqual(["/", "/live", "/alerts", "/admin"]);
    expect(open("supervisor")).toEqual(pages);
    expect(open("auditor")).toEqual(["/", "/reports", "/audit"]);
    expect(open("admin")).toEqual(["/", "/admin"]);
    expect(mayOpen("/alerts/", "admin")).toBe(false);
  });
});

describe("answers from the backend", () => {
  it("reads both kinds of error", () => {
    expect(toError(409, { detail: "Taken", code: "alert_closed" })).toMatchObject({ status: 409, message: "Taken", code: "alert_closed" });
    expect(toError(422, { detail: [{ loc: ["body", "note"], msg: "too short" }] }).message).toBe("note: too short");
    expect(toError(500, null).message).toBe("The request failed. Try again.");
    expect(toError(404, { detail: "Not Found" }).missingRoute).toBe(true);
    expect(toError(404, { detail: "Not found" }).missingRoute).toBe(false);
  });
  it("repeats list filters and leaves out empty ones", () => {
    expect(withQuery("/x", { status: ["a", "b"], cursor: null, q: "", n: 0 })).toBe("/x?status=a&status=b&n=0");
  });
  it("formats positions", () => { expect([0, 61_000, 3_723_000, null].map(position)).toEqual(["0:00", "1:01", "1:02:03", "–:––"]); });
});
