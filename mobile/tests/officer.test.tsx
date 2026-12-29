import { act, fireEvent, render, screen } from "@testing-library/react-native";
import { ApiError } from "@/api/http";
import { type Alert, OfficerApi } from "@/officer/api";
import { Feed, feedUrl, urgent, waitingAfter } from "@/officer/feed";
import { OfficerApp } from "@/officer/OfficerApp";

const alert: Alert = { alertId: "a1", callId: "c1", source: "ai", category: "threat", severity: "high", status: "open", requiresHumanReview: true, createdAt: "2026-12-29T08:00:00Z", acknowledgedAt: null, closure: null };
const officer = { id: "o", staffNo: "MON-A", name: "Test Monitor", role: "monitor" };
class Socket { static last: Socket; onopen?: () => void; onmessage?: (m: { data: string }) => void; onclose?: () => void; sent: string[] = []; constructor(readonly url: string) { Socket.last = this; } send(t: string) { this.sent.push(t); } close() {} }

function fake(role = "monitor") {
  const api = new OfficerApi("http://x");
  api.discover = jest.fn(async () => ({ mode: "password" as const, officer: null }));
  api.signIn = jest.fn(async () => ({ ...officer, role }));
  api.signOut = jest.fn(async () => {});
  api.alerts = jest.fn(async () => ({ notice: "An indicator, not proof.", alerts: [alert], nextCursor: null }));
  api.alert = jest.fn(async () => ({ ...alert, notice: "An indicator, not proof.", incidentIds: [], finding: { explanation: "Why", innocentReading: "Harmless", transcriptIncomplete: false } }));
  api.acknowledge = jest.fn(async () => alert);
  api.incidents = jest.fn(async () => ({ incidents: [] }));
  api.ticket = jest.fn(async () => ({ ticket: "one-use" }));
  return api;
}
const run = (ms: number) => act(async () => { await jest.advanceTimersByTimeAsync(ms); });
const press = async (name: string | RegExp) => { await fireEvent.press(screen.getByRole("button", { name })); await run(10); };
async function signedIn(api = fake()) {
  await render(<OfficerApp api={api} />);
  await run(10);
  await fireEvent.changeText(screen.getByLabelText("Staff number"), "MON-A");
  await fireEvent.changeText(screen.getByLabelText("Password"), "synthetic");
  await press("Sign in");
  return api;
}
beforeEach(() => { jest.useFakeTimers(); global.WebSocket = Socket as never; });
afterEach(() => jest.useRealTimers());

test("alerts, filter, detail and acknowledgement", async () => {
  const api = await signedIn();
  await fireEvent.press(screen.getByRole("checkbox", { name: "Critical" }));
  await run(10);
  expect(api.alerts).toHaveBeenLastCalledWith(expect.objectContaining({ severity: ["critical"] }));
  await press(/High, Threat/);
  expect(screen.getByText("Harmless")).toBeTruthy();
  await press("Acknowledge and take it");
  await press("Acknowledge");
  expect(api.acknowledge).toHaveBeenCalledWith("a1");
  expect(screen.queryByText(/Resolve|Dismiss/)).toBeNull(); // decisions stay on the dashboard
});
test("the feed signs in with a ticket, shows a banner without any words of the call", async () => {
  await signedIn();
  const s = Socket.last;
  await act(async () => { s.onopen!(); s.onmessage!({ data: '{"type":"hello","eventId":5}' }); });
  expect(s.url).not.toContain("one-use");
  expect(JSON.parse(s.sent[0]!)).toEqual({ type: "auth", ticket: "one-use" });
  expect(screen.getByTestId("feed")).toHaveTextContent("Live updates on");
  await act(async () => { s.onmessage!({ data: '{"type":"transcript.final","eventId":6,"text":"private words"}' }); });
  await act(async () => { s.onmessage!({ data: '{"type":"alert.created","eventId":7,"alertId":"a2","severity":"critical","category":"help_request","status":"open"}' }); });
  expect(screen.getByText("New critical alert: Help request")).toBeTruthy();
  expect(screen.queryByText(/private words/)).toBeNull();
});
test("without the feed it says so and reads the list again", async () => {
  const api = await signedIn();
  await act(async () => { Socket.last.onclose!(); });
  expect(screen.getByTestId("feed")).toHaveTextContent(/No live connection/);
  const before = jest.mocked(api.alerts).mock.calls.length;
  for (let i = 0; i < 2; i++) { await run(40_000); await act(async () => { Socket.last.onclose!(); }); }
  expect(jest.mocked(api.alerts).mock.calls.length).toBeGreaterThan(before);
});
test("an auditor sees no alerts, and none are asked for", async () => {
  const api = await signedIn(fake("auditor"));
  expect(screen.getByText(/monitors and supervisors/)).toBeTruthy();
  expect(api.alerts).not.toHaveBeenCalled();
});
test("a session that ended, or 15 minutes without use, shows the sign-in", async () => {
  const fetchMock = jest.fn(async () => ({ ok: false, status: 401, text: async () => '{"detail":"Sign in again"}' }));
  global.fetch = fetchMock as never;
  const api = fake();
  api.incidents = OfficerApi.prototype.incidents.bind(api);
  await signedIn(api);
  await press("Incidents");
  expect(screen.getByTestId("problem")).toHaveTextContent(/sign-in has ended/);
  await fireEvent.changeText(screen.getByLabelText("Staff number"), "MON-A");
  await fireEvent.changeText(screen.getByLabelText("Password"), "synthetic");
  await press("Sign in");
  await run(15 * 60_000 + 20_000);
  expect(api.signOut).toHaveBeenCalled();
  expect(screen.getByTestId("problem")).toHaveTextContent(/not used/);
});
test("which sign-in the backend has", async () => {
  const api = new OfficerApi("http://x");
  for (const [status, mode] of [[401, "password"], [404, "development"]] as const) {
    global.fetch = (async () => ({ ok: false, status, text: async () => "{}" })) as never;
    expect(await api.discover()).toEqual({ mode, officer: null });
  }
  global.fetch = (async () => ({ ok: false, status: 503, text: async () => "{}" })) as never;
  jest.useRealTimers();
  await expect(api.discover()).rejects.toBeInstanceOf(ApiError);
});
test("a newer alert never hides a help request that nobody opened", () => {
  const e = (alertId: string, severity: "critical" | "high", status = "open", type = "alert.created") => ({ type, alertId, severity, status });
  const ids = (list: { alertId?: string }[]) => list.map((x) => x.alertId).join();
  let w = waitingAfter([], e("ai", "high"));
  w = waitingAfter(w, e("help", "critical"));
  w = waitingAfter(w, e("ai2", "high"));
  expect(ids(w)).toBe("help,ai,ai2");
  expect(ids(waitingAfter(w, e("help", "critical", "acknowledged", "alert.updated")))).toBe("ai,ai2");
});
test("feed addresses, repeats and what deserves a banner", () => {
  expect(feedUrl("https://h", 4)).toBe("wss://h/v1/live/events?after=4");
  expect(feedUrl("", null, "http://localhost:3200")).toBe("ws://localhost:3200/v1/live/events");
  const event = jest.fn();
  const f = new Feed(new OfficerApi(""), { state: () => {}, refresh: () => {}, event });
  f.receive('{"type":"hello","eventId":3}');
  f.receive('{"type":"alert.created","eventId":4,"alertId":"x"}');
  f.receive('{"type":"alert.created","eventId":4,"alertId":"x"}');
  f.receive("not json");
  expect(event).toHaveBeenCalledTimes(1);
  expect(urgent({ type: "alert.created", alertId: "x", severity: "low" })).toBe(false);
  expect(urgent({ type: "alert.updated", alertId: "x", severity: "high", status: "acknowledged", change: "severity_raised" })).toBe(false);
});
