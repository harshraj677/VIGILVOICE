import type { CallStatus, DeviceApi } from "@/api/device";
import { ApiError } from "@/api/http";
import { Call, LIMITS } from "@/calling/call";
import type { Media, MediaEvents } from "@/media/types";

const contact = { contactId: "c", relation: "mother", phoneEnding: "0001", private: false };
const pass = { roomToken: "t", roomUrl: "ws://x", roomTokenExpiresInSeconds: 120 };
const now: CallStatus = { status: "waiting", monitored: true, monitoring: "pending", secondsLeft: 600, otherSideNotice: false, ended: false };
let on: MediaEvents;
let log: string[];
let ids: number;

function make(over: Partial<Record<keyof DeviceApi, unknown>> = {}, monitored = true, media: Partial<Media> = {}) {
  log = []; ids = 0;
  const step = <T,>(name: string, value: T) => jest.fn(async () => { log.push(name); return value; });
  const api = {
    call: step("call", { callId: "1", monitored, ...pass }), renew: step("renew", { ...pass, roomToken: "t2" }), status: jest.fn(async () => now),
    noticeHeard: step("notice", undefined), help: step("help", undefined), end: step("end", { durationSec: 1 }), ...over,
  } as unknown as jest.Mocked<DeviceApi>;
  const m = {
    askForMic: step("mic?", "granted"), open: jest.fn(async (_u: string, _t: string, e: MediaEvents) => { log.push("open"); on = e; }),
    mute: jest.fn(async () => {}), speaker: null, close: step("close", undefined), ...media,
  } as unknown as jest.Mocked<Media>;
  return { api, m, call: new Call(api, m, contact, () => `id-${++ids}`) };
}
const settle = () => jest.advanceTimersByTimeAsync(0);
beforeEach(() => jest.useFakeTimers());
afterEach(() => jest.useRealTimers());

const active = { ...now, status: "active" as const, monitoring: "monitored" as const };
async function talking(...args: Parameters<typeof make>) {
  const all = make(...args);
  await all.call.request();
  await all.call.accept();
  await settle();
  return all;
}

test("the microphone starts only after the notice, the permission and the acknowledgement, in that order", async () => {
  const { call, m } = make();
  await call.request();
  expect(call.state).toMatchObject({ phase: "notice", monitored: true, monitoring: "unknown" });
  expect(m.askForMic).not.toHaveBeenCalled();
  await call.accept();
  expect(log).toEqual(["call", "mic?", "notice", "open"]);
  expect(call.state.phase).toBe("talking");
});
test("without permission nothing is acknowledged or joined", async () => {
  const { call } = make({}, true, { askForMic: jest.fn(async () => "denied" as const) });
  await call.request();
  await call.accept();
  expect(log).toEqual(["call"]);
  expect(call.state).toMatchObject({ phase: "notice", problem: "mic" });
});
test("a private call sends no monitoring acknowledgement", async () => {
  await talking({ status: async () => ({ ...now, monitored: false, monitoring: "private" }) }, false);
  expect(log).toEqual(["call", "mic?", "open"]);
});
test("going back while the call is being made still ends it on the server", async () => {
  let answer: (v: unknown) => void = () => {};
  const { call, api } = make({ call: () => new Promise((ok) => { answer = ok; }) });
  void call.request();
  void call.finish("you");
  await settle();
  answer({ callId: "1", monitored: true, ...pass });
  await settle();
  expect(api.end).toHaveBeenCalledWith("1");
  expect(call.state.phase).toBe("ended");
});
test("going back while the permission is asked never opens the microphone", async () => {
  let allow: (v: "granted") => void = () => {};
  const { call, m } = make({}, true, { askForMic: () => new Promise((ok) => { allow = ok; }) });
  await call.request();
  const accepting = call.accept();
  await call.finish("you");
  allow("granted");
  await accepting;
  expect(m.open).not.toHaveBeenCalled();
  expect(log).not.toContain("notice");
});
test("a pass that is nearly too old is renewed", async () => {
  const { call, m } = make();
  await call.request();
  jest.setSystemTime(Date.now() + LIMITS.passMs + 1);
  await call.accept();
  expect(m.open.mock.calls[0]![1]).toBe("t2");
});
test("monitoring is only what the server last said, and unknown when it does not answer", async () => {
  const { call, api } = await talking();
  expect(call.state.monitoring).toBe("pending");
  api.status.mockResolvedValue({ ...now, status: "active", monitoring: "monitored" });
  await jest.advanceTimersByTimeAsync(LIMITS.quickMs);
  expect(call.state.monitoring).toBe("monitored");
  api.status.mockRejectedValue(new ApiError(503, "x"));
  await jest.advanceTimersByTimeAsync(LIMITS.slowMs);
  expect(call.state.monitoring).toBe("unknown");
  api.status.mockResolvedValue({ ...now, status: "active", monitoring: "monitored" });
  await jest.advanceTimersByTimeAsync(LIMITS.quickMs);
  expect(call.state.monitoring).toBe("monitored");
});
test("if monitoring fails, the call ends and the microphone is released before the server is told", async () => {
  const { call, api } = await talking();
  api.status.mockResolvedValue({ ...now, monitoring: "failed" });
  await jest.advanceTimersByTimeAsync(LIMITS.quickMs);
  expect(call.state.end).toMatchObject({ reason: "monitoring", confirmed: true });
  expect(log.slice(-2)).toEqual(["close", "end"]);
});
test("a lost connection has 20 seconds", async () => {
  const { call } = await talking();
  on.reconnecting();
  await jest.advanceTimersByTimeAsync(10_000);
  on.reconnected();
  await jest.advanceTimersByTimeAsync(15_000);
  expect(call.state).toMatchObject({ phase: "talking", link: "ok" });
  on.reconnecting();
  await jest.advanceTimersByTimeAsync(20_000);
  expect(call.state.end?.reason).toBe("network");
});
test("the other person has 10 seconds to come back, and time counts from when both were there", async () => {
  const { call } = await talking();
  await jest.advanceTimersByTimeAsync(5_000);
  on.otherSide(true);
  await jest.advanceTimersByTimeAsync(30_000);
  on.otherSide(false);
  await jest.advanceTimersByTimeAsync(5_000);
  on.otherSide(true);
  on.otherSide(false);
  await jest.advanceTimersByTimeAsync(10_000);
  expect(call.state.end).toEqual({ reason: "other_left", seconds: 45, confirmed: true });
});
test("sound waits for the server's confirmation, starts once, and a private call does not wait", async () => {
  const { call, api, m } = await talking();
  await jest.advanceTimersByTimeAsync(5_000);
  await call.mute(false); // pressing cannot hurry it
  expect(m.mute).not.toHaveBeenCalled();
  expect(call.state.micStarted).toBe(false);
  api.status.mockResolvedValue(active);
  await jest.advanceTimersByTimeAsync(LIMITS.quickMs + LIMITS.slowMs * 2);
  expect(m.mute.mock.calls).toEqual([[false]]);
  const quiet = await talking({ status: async () => ({ ...now, monitored: false, monitoring: "private" }) }, false);
  expect(quiet.m.mute.mock.calls).toEqual([[false]]);
});
test("if the app is out of sight when the server is ready, the microphone stays off", async () => {
  const { call, api, m } = await talking();
  await call.leftScreen();
  api.status.mockResolvedValue(active);
  await jest.advanceTimersByTimeAsync(LIMITS.quickMs);
  call.returned();
  expect(m.mute).not.toHaveBeenCalledWith(false);
  expect(call.state).toMatchObject({ micStarted: true, muted: true, mutedBecause: "away" });
});
test("leaving while the microphone is still starting turns it off once it has started", async () => {
  let started: () => void = () => {};
  const mute = jest.fn((on: boolean) => (on ? Promise.resolve() : new Promise<void>((ok) => { started = ok; })));
  const { call } = await talking({ status: jest.fn(async () => active) }, true, { mute });
  await jest.advanceTimersByTimeAsync(10);
  expect(call.state.micStarted).toBe(false); // not claimed before it is so
  await call.leftScreen();
  started();
  await settle();
  expect(mute.mock.calls).toEqual([[false], [true]]);
  expect(call.state).toMatchObject({ muted: true, mutedBecause: "away" });
});
test("leaving the screen turns the microphone off, and coming back does not turn it on", async () => {
  const { call, m } = await talking({ status: jest.fn(async () => active) });
  m.mute.mockClear();
  await call.leftScreen();
  call.returned();
  await settle();
  expect(m.mute.mock.calls).toEqual([[true]]);
  expect(call.state).toMatchObject({ muted: true, mutedBecause: "away" });
  await call.mute(false);
  expect(call.state).toMatchObject({ muted: false, mutedBecause: null });
});
test("a microphone that was taken away is not restarted without a new permission", async () => {
  const ask = jest.fn(async () => "granted" as "granted" | "denied");
  const { call, m } = await talking({ status: jest.fn(async () => active) }, true, { askForMic: ask });
  m.mute.mockClear();
  on.micLost();
  expect(call.state).toMatchObject({ muted: true, mutedBecause: "lost" });
  expect(m.mute).not.toHaveBeenCalled();
  ask.mockResolvedValue("denied");
  await call.mute(false);
  expect(call.state.muted).toBe(true);
  expect(m.mute).not.toHaveBeenCalled();
});
test("one press for help is one ID, however often it is retried or pressed", async () => {
  const { call, api } = await talking({ help: jest.fn().mockRejectedValueOnce(new ApiError(503, "x")).mockResolvedValue(undefined) });
  await call.help();
  expect(call.state.help).toBe("failed");
  await Promise.all([call.help(), call.help()]);
  await call.help();
  expect(call.state.help).toBe("sent");
  expect(api.help.mock.calls).toEqual([["1", "id-1"], ["1", "id-1"]]);
  await jest.advanceTimersByTimeAsync(LIMITS.helpAgainMs);
  await call.help();
  expect(api.help).toHaveBeenLastCalledWith("1", "id-2");
});
test("a session that has ended closes the call", async () => {
  const { call, api } = await talking();
  api.status.mockRejectedValue(new ApiError(401, "x"));
  await jest.advanceTimersByTimeAsync(LIMITS.quickMs);
  expect(call.state.end?.reason).toBe("session");
  expect(log).toContain("close");
});
test("an end that the server did not confirm is not reported as confirmed", async () => {
  const { call } = await talking({ end: async () => { throw new ApiError(503, "x"); } });
  await call.finish("you");
  expect(call.state.end).toMatchObject({ reason: "you", confirmed: false });
});
test("a room that closed is explained by the server, not guessed", async () => {
  const { call, api } = await talking();
  api.status.mockResolvedValue({ ...now, status: "ended", ended: true, monitoring: "ended", secondsLeft: 0 });
  on.closed();
  await settle();
  expect(call.state.end?.reason).toBe("time");
});
test("if the room closed just before the server recorded why, it is asked once more", async () => {
  const { call, api } = await talking();
  api.status.mockReset().mockResolvedValueOnce(now).mockResolvedValue({ ...now, monitoring: "failed" });
  on.closed();
  await jest.advanceTimersByTimeAsync(LIMITS.quickMs * 2);
  expect(call.state.end?.reason).toBe("monitoring");
});
test.each([["already_in_call", 409, "busy"], ["not_a_contact", 422, "refused"], ["no_worker", 503, "unavailable"]])("%s", async (code, status, problem) => {
  const { call } = make({ call: async () => { throw new ApiError(status, "x", code); } });
  await call.request();
  expect(call.state.problem).toBe(problem);
});
test("a failed connection can be tried again with a new pass", async () => {
  const { call, m } = make();
  await call.request();
  m.open.mockRejectedValueOnce(new Error("no"));
  await call.accept();
  expect(call.state).toMatchObject({ phase: "notice", problem: "connect" });
  await call.accept();
  expect(call.state.phase).toBe("talking");
  expect(m.open.mock.calls[1]![1]).toBe("t2");
});
