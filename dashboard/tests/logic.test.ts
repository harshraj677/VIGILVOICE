import { describe, expect, it } from "vitest";
import { toError, withQuery } from "@/lib/api/client";
import type { Alert, LiveEvent, Line, LiveSession, Monitoring } from "@/lib/api/types";
import { CONTRACT, versionProblem } from "@/lib/version";
import { partsView, providerReason, silenceView, stageView } from "@/lib/pipeline";
import { callLength, callView, eventLabel, failureText, indicatorLabel, isStandIn, innocentNote, istDay, monitoringView, position, statusLabel, timeSpan, transcriptionView, waitingText } from "@/lib/format";
import { EventGate, addLine, bringsWords, heardAfter, noticesAfter, retryDelay, sounds, type Heard, type Notice } from "@/lib/live-core";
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

const call = (s: Partial<LiveSession>): LiveSession => ({
  sessionId: "a", callId: "a", status: "active", monitored: true, inmateId: "i", createdAt: "2026-12-30T06:00:00Z", expiresAt: "2026-12-30T06:30:00Z",
  notice: { inmate: null, outside: null }, captureStartedAt: "2026-12-30T06:00:10Z", endedAt: null, endReason: null, transcription: "ok", monitoring: "monitored",
  failure: null, failedAt: null, missingAudio: [], inmate: null, contact: null, participants: [], transcribedBy: [], alerts: { total: 0, pending: 0 }, ...s });

describe("several calls at once", () => {
  it("tells monitored, disconnected, failed and completed calls apart", () => {
    const left = [{ side: "inmate" as const, connected: false, joins: 1 }, { side: "outside" as const, connected: true, joins: 1 }];
    expect(callView(call({})).label).toBe("Monitored");
    expect(callView(call({ participants: left }))).toMatchObject({ label: "Disconnected", detail: expect.stringContaining("Prisoner left") });
    expect(callView(call({ monitoring: "failed", failure: "worker_lost", participants: left }))).toMatchObject({ label: "Failed", detail: expect.stringContaining("live worker stopped") });
    expect(callView(call({ status: "ending", monitoring: "ended", participants: left })).label).toBe("Ending");
    expect(callView(call({ status: "ended", monitoring: "ended", endReason: "party_left", participants: left }))).toMatchObject({ label: "Completed", detail: expect.stringContaining("hung up") });
    expect(callView(call({ status: "ended", monitoring: "ended", endReason: "ended_by_officer", captureStartedAt: null })).label).toBe("Ended, never monitored");
    expect(callView(call({ status: "waiting", monitoring: "pending", participants: [{ side: "inmate", connected: false, joins: 0 }] })).label).toBe("Not monitored yet");
  });
  it("never lets the words of one call reach another", () => {
    const say = (callId: string, channel: string, text: string, type = "transcript.final"): LiveEvent => ({ type, callId, channel, text });
    let all: Record<string, Heard[]> = {};
    for (const e of [say("a", "inmate", "hel", "transcript.partial"), say("b", "inmate", "other"), say("a", "inmate", "hello"), say("a", "outside", "yes"), { type: "alert.created", callId: "b" }, { type: "transcript.final", callId: "b" }]) all = heardAfter(all, e);
    expect(all).toEqual({ a: [{ side: "inmate", text: "hello", interim: false }, { side: "outside", text: "yes", interim: false }], b: [{ side: "inmate", text: "other", interim: false }] });
  });
  it("counts a call from its start to its end", () => {
    expect(callLength(call({}), Date.parse("2026-12-30T06:01:05Z"))).toBe("1:05");
    expect(callLength(call({ endedAt: "2026-12-30T06:00:30Z" }), Date.now())).toBe("0:30");
    expect(callLength(call({}), 0)).toBe("0:00"); // this computer's clock may be behind
  });
  it("names the provider and marks a stand-in", () => {
    const by = (model: string) => [{ side: "inmate" as const, provider: "google", model, state: "open", error: null }];
    expect(transcriptionView(call({ transcribedBy: by("gemini-transcribe-live-1") }))).toMatchObject({ by: "Google Gemini", state: "Working", standIn: false });
    expect(transcriptionView(call({ transcribedBy: by("stand-in-speech"), transcription: "down" }))).toMatchObject({ standIn: true, tone: "bad" });
    expect(transcriptionView(call({ transcription: "off" })).state).toBe("Not started");
    expect([isStandIn("stand-in-judge"), isStandIn("gemini-3.5-flash-lite"), isStandIn(undefined)]).toEqual([true, false, false]);
  });
  it("says why a call broke or ended", () => {
    expect(eventLabel({ type: "session.error", code: "no_audio" })).toBe("Error: No audio arrived from one side");
    expect(eventLabel({ type: "session.participant_left", side: "outside" })).toBe("Outside party disconnected");
    expect(eventLabel({ type: "transcript.final" })).toBeNull();
    expect(["open", "acknowledged", "resolved"].map(statusLabel)).toEqual(["Pending review", "Acknowledged", "Reviewed"]);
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
    expect(failureText("transcription_failed", "all_parts_failed")).toBe("All parts failed.");
    expect(failureText(null, null)).toBe("No reason was recorded.");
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

describe("the harmless reading of a finding", () => {
  it("is shown as supported only when the call was quoted for it", () => {
    expect(innocentNote({ innocentReading: "A play.", innocentReadingSupported: true, foundBy: "model" })).toBeNull();
    expect(innocentNote({ innocentReading: "Angry exaggeration." })).toContain("quoted nothing"); // before prompt v2
    expect(innocentNote({ innocentReading: null, foundBy: "model" })).toContain("no words in the transcript");
    expect(innocentNote({ innocentReading: null, foundBy: "rules" })).toContain("Not assessed");
  });
  it("names every indicator, and new ones too", () => {
    expect(indicatorLabel("weapon")).toBe("Weapon");
    expect(indicatorLabel("some_new_kind")).toBe("Some new kind");
  });
});

describe("what each part of a call is doing", () => {
  const side = (stage: string, reason: string | null = null, lastSoundAt: string | null = "2026-12-30T06:00:00Z") =>
    ({ side: "inmate" as const, stage, reason, lastSoundAt, onBridge: true, lastBridgeAudioAt: null, framesReceived: 1, audioMs: 20, framesDiscarded: 0, untranscribedMs: 0, waitingMs: 0, lastAudioAt: null, lastWordsAt: null });
  const part = (state: string, more = {}) => ({ bridge: { state: "unknown", exchange: null }, room: "connected", sides: [side("transcribing")], detection: { state, waiting: 0, failed: 0, lastFinishedAt: null, reason: null, ...more } });
  it("says why words are missing", () => {
    expect(stageView(side("provider_unavailable", "no_key"))).toMatchObject({ label: "Provider unavailable", tone: "bad", detail: expect.stringContaining("No AI provider key") });
    expect(silenceView({ sides: [side("receiving_audio"), side("provider_unavailable", "auth:401")] })).toContain("refused the key");
    expect(silenceView({ sides: [side("waiting_for_authorisation")] })).toContain("monitoring notice");
    expect(providerReason("something_new:500")).toBe("Something new.");
  });
  it("does not call audio without words transcribed", () => {
    expect(stageView(side("receiving_audio")).label).toBe("Receiving audio");
    expect(stageView(side("receiving_audio", null, null)).detail).toContain("only silence");
    expect(stageView(side("unheard_of"))).toMatchObject({ label: "Not known", tone: "wait" });
  });
  it("never shows a part as working unless it reported so", () => {
    const states = (state: string, more = {}) => Object.fromEntries(partsView(part(state, more)));
    expect(states("running")["AI detection"]!.tone).toBe("good");
    expect(states("running", { failed: 2 })["AI detection"]!.tone).toBe("bad");
    for (const s of ["offline", "switched_off", "no_key", "unknown"]) expect(states(s)["AI detection"]!.tone).not.toBe("good");
    expect(states("running")["SIP bridge"]!.label).toBe("Not known");
  });
  it("tells an exact match from an AI finding", () => {
    expect(innocentNote({ innocentReading: null, foundBy: "dictionary" })).toContain("usual sense");
  });
});

describe("whether the service fits this screen", () => {
  const v = (more = {}) => ({ contract: CONTRACT, build: "a", startedAt: "", services: {}, outdated: [], ...more });
  it("names what must be restarted, and says nothing when all fit", () => {
    expect(versionProblem(v())).toBeNull();
    expect(versionProblem(null, 404)).toContain("Restart the API");
    expect(versionProblem(v({ contract: CONTRACT - 1 }))).toContain("older than this screen");
    expect(versionProblem(v({ contract: CONTRACT + 1 }))).toContain("Reload the page");
    expect(versionProblem(v({ outdated: ["live", "bridge"] }))).toContain("Live worker, SIP bridge");
    expect(versionProblem(null, 0)).toBeNull();
  });
});
