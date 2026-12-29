// The backend's event feed, WS /v1/live/events. If it cannot be opened, the lists are read
// again every 15 seconds, and the screen says so.
import type { OfficerApi, Severity } from "./api";

export interface Event_ { type: string; eventId?: number; alertId?: string; severity?: Severity; category?: string; source?: string; status?: string; change?: string }
export type FeedState = "connecting" | "live" | "checking";
export const POLL_MS = 15_000;
export const retryDelay = (attempt: number, random = Math.random()) => Math.min(30_000, 1000 * 2 ** Math.min(attempt, 5)) * (0.75 + random * 0.5);

/** An alert that deserves a banner. It says what kind it is, never what was said. */
export const urgent = (e: Event_) =>
  (e.severity === "critical" || e.severity === "high") && !!e.alertId && (e.status ?? "open") === "open"
  && (e.type === "alert.created" || (e.type === "alert.updated" && e.change === "severity_raised"));

/** The alerts waiting behind the banner: critical first, then the oldest. One that somebody took up leaves. */
export function waitingAfter(now: Event_[], e: Event_): Event_[] {
  if (!e.alertId || !e.type.startsWith("alert.")) return now;
  const known = now.some((x) => x.alertId === e.alertId);
  if ((e.status ?? "open") !== "open") return known ? now.filter((x) => x.alertId !== e.alertId) : now;
  if (!urgent(e)) return now;
  const list = known ? now.map((x) => (x.alertId === e.alertId ? e : x)) : [...now, e];
  return list.sort((a, b) => Number(b.severity === "critical") - Number(a.severity === "critical"));
}

export function feedUrl(base: string, after: number | null, page?: string) {
  const at = (base || page || "").replace(/^http/, "ws");
  return `${at}/v1/live/events${after === null ? "" : `?after=${after}`}`;
}

export class Feed {
  private socket: WebSocket | null = null;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private last: number | null = null;
  private attempt = 0;
  private stopped = false;
  constructor(private api: OfficerApi, private on: { state(s: FeedState): void; event(e: Event_): void; refresh(): void }) {}

  start() { this.stopped = false; void this.open(); }
  stop() {
    this.stopped = true;
    clearTimeout(this.timer);
    this.socket?.close();
    this.socket = null;
  }
  private async open() {
    try {
      const { ticket } = await this.api.ticket(); // one use, and never in the address
      if (this.stopped) return;
      const socket = new WebSocket(feedUrl(this.api.base, this.last, globalThis.location?.origin));
      this.socket = socket;
      socket.onopen = () => socket.send(JSON.stringify({ type: "auth", ticket }));
      socket.onmessage = (m) => this.receive(String(m.data));
      socket.onclose = () => { if (this.socket === socket) this.again(); };
    } catch {
      this.again();
    }
  }
  receive(text: string) {
    let e: Event_;
    try { e = JSON.parse(text) as Event_; } catch { return; }
    if (e.type === "hello") {
      this.attempt = 0;
      this.last = Math.max(this.last ?? 0, e.eventId ?? 0);
      this.on.state("live");
      this.on.refresh();
      return;
    }
    if (e.eventId !== undefined) {
      if (this.last !== null && e.eventId <= this.last) return; // a repeat
      this.last = e.eventId;
    }
    // Words of a call also come over this feed. This app has no use for them and drops them.
    if (/^(alert|incident)\./.test(e.type)) this.on.event(e);
  }
  private again() {
    this.socket = null;
    if (this.stopped) return;
    this.on.state("checking");
    this.on.refresh();
    this.timer = setTimeout(() => void this.open(), Math.max(POLL_MS, retryDelay(this.attempt++)));
  }
}
