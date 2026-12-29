import { describe, expect, it } from "vitest";
import { toError, withQuery } from "@/lib/api/client";
import type { Alert, LiveEvent, Line, Monitoring } from "@/lib/api/types";
import { failureText, indicatorLabel, innocentView, istDay, monitoringView, position, waitingText } from "@/lib/format";
import { EventGate, addLine, noticesAfter, retryDelay, sounds, type Notice } from "@/lib/live-core";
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

describe("recordings that wait or failed", () => {
  it("says what a queued recording waits for", () => {
    expect(waitingText("ffmpeg_missing")).toMatch(/ffmpeg.*Tell an administrator/);
    expect(waitingText("something_new")).toMatch(/^Something new\./);
    expect(waitingText(null)).toMatch(/Waiting for its turn/);
  });
  it("prefers the reason that says more", () => {
    expect(failureText("unreadable_audio", null)).toMatch(/could not be read/);
    expect(failureText("transcription_failed", "rejected_audio")).toMatch(/refused this audio/);
    expect(failureText("transcription_failed", "all_parts_failed")).toBe("all parts failed");
    expect(failureText(null, null)).toBe("no reason was recorded");
  });
});

describe("answers from the backend", () => {
  it("reads both kinds of error", () => {
    expect(toError(409, { detail: "Taken", code: "alert_closed" })).toMatchObject({ status: 409, message: "Taken", code: "alert_closed" });
    expect(toError(422, { detail: [{ loc: ["body", "note"], msg: "too short" }] }).message).toBe("note: too short");
    expect(toError(500, null).message).toBe("The request failed. Try again.");
    expect(toError(404, { detail: "Not Found" }).missingRoute).toBe(true);
    // Not JSON, so not from the backend: no word about prisons, and no development sign-in.
    expect(toError(404, null).message).toMatch(/does not lead to the VIGILVOICE service/);
    expect(toError(404, null).missingRoute).toBe(false);
    expect(toError(404, { detail: "Not found" }).missingRoute).toBe(false);
  });
  it("repeats list filters and leaves out empty ones", () => {
    expect(withQuery("/x", { status: ["a", "b"], cursor: null, q: "", n: 0 })).toBe("/x?status=a&status=b&n=0");
  });
  it("formats positions", () => { expect([0, 61_000, 3_723_000, null].map(position)).toEqual(["0:00", "1:01", "1:02:03", "–:––"]); });
});

describe("the harmless reading of a finding", () => {
  it("is shown as supported only when the call was quoted for it", () => {
    expect(innocentView({ innocentReading: "A play.", innocentReadingSupported: true, foundBy: "model" })).toBe("A play.");
    expect(innocentView({ innocentReading: "Angry exaggeration." })).toContain("quoted nothing"); // before prompt v2
    expect(innocentView({ innocentReading: null, foundBy: "model" })).toContain("no words in the transcript");
    expect(innocentView({ innocentReading: null, foundBy: "rules" })).toContain("Not assessed");
  });
  it("names every indicator, and new ones too", () => {
    expect(indicatorLabel("weapon")).toBe("Weapon");
    expect(indicatorLabel("some_new_kind")).toBe("Some new kind");
  });
});
