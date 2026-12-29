// One call, from choosing a contact to the end. No screens here, so that it can be tested.
//
// Four rules hold throughout:
// - the microphone starts only after the notice, the person's agreement and the permission;
// - in a monitored call it also waits until the server confirms the capture. Sound that
//   arrives before that stops the transcription of the whole call (Module 02, known);
// - what the screen says about monitoring is what the server last said, or "unknown";
// - the microphone is released before anything else when a call ends.
import type { Contact, DeviceApi, Monitoring, RoomPass } from "@/api/device";
import { ApiError } from "@/api/http";
import type { Media, Quality } from "@/media/types";

export type EndReason = "you" | "other_left" | "network" | "time" | "session" | "monitoring" | "server";
export type Problem = "mic" | "connect" | "refused" | "unavailable" | "busy";
export type HelpState = "idle" | "sending" | "sent" | "failed";
export interface CallState {
  phase: "requesting" | "notice" | "connecting" | "talking" | "ending" | "ended";
  contact: Contact;
  monitored: boolean | null; // from the server. null until it answers
  monitoring: Monitoring | "unknown";
  link: "ok" | "reconnecting";
  quality: Quality;
  otherSide: "waiting" | "here" | "left";
  micStarted: boolean; // false: the server is not ready for sound yet
  muted: boolean;
  mutedBecause: "away" | "lost" | null; // the app muted, not the person
  speaker: boolean | null; // null: cannot be chosen here
  startedAt: number | null; // both sides joined
  endsAt: number | null;
  help: HelpState;
  problem: Problem | null;
  end: { reason: EndReason; seconds: number | null; confirmed: boolean } | null;
}
export const LIMITS = { reconnectMs: 20_000, leftMs: 10_000, passMs: 90_000, quickMs: 1_000, slowMs: 8_000, helpAgainMs: 60_000 };
type Timer = ReturnType<typeof setTimeout>;

export class Call {
  state: CallState;
  private listeners = new Set<() => void>();
  private timers: Record<string, Timer | undefined> = {};
  private callId: string | null = null;
  private pass: (RoomPass & { at: number }) | null = null;
  private helpId: string | null = null;
  private away = false;
  private starting = false;

  constructor(private api: DeviceApi, private media: Media, contact: Contact,
              private newId: () => string, private limits = LIMITS) {
    this.state = {
      phase: "requesting", contact, monitored: null, monitoring: "unknown", link: "ok", quality: "unknown",
      otherSide: "waiting", micStarted: false, muted: false, mutedBecause: null, speaker: media.speaker ? false : null,
      startedAt: null, endsAt: null, help: "idle", problem: null, end: null,
    };
  }
  subscribe = (f: () => void) => { this.listeners.add(f); return () => { this.listeners.delete(f); }; };
  get = () => this.state;
  private set(change: Partial<CallState>) {
    this.state = { ...this.state, ...change };
    this.listeners.forEach((f) => f());
  }
  private later(name: string, ms: number, f: () => void) {
    clearTimeout(this.timers[name]);
    this.timers[name] = setTimeout(f, ms);
  }
  private cancel(name: string) { clearTimeout(this.timers[name]); this.timers[name] = undefined; }
  private get over() { return this.state.phase === "ending" || this.state.phase === "ended"; }

  /** Asks the server for the call. It decides whether the call is allowed and monitored. */
  async request() {
    this.set({ phase: "requesting", problem: null });
    try {
      const made = await this.api.call(this.state.contact.contactId);
      this.callId = made.callId;
      this.pass = { ...made, at: Date.now() };
      if (this.over) { await this.tellServer(); return; } // the person went back meanwhile
      this.set({ phase: "notice", monitored: made.monitored });
    } catch (e) {
      if (this.over || this.sessionOver(e)) return;
      const code = e instanceof ApiError ? e.code : null;
      const status = e instanceof ApiError ? e.status : 0;
      this.set({ problem: code === "already_in_call" ? "busy" : status === 404 || status === 422 ? "refused" : "unavailable" });
    }
  }

  /** The person heard the notice and pressed Call. */
  async accept() {
    const callId = this.callId;
    if (this.state.phase !== "notice" || !callId || !this.pass) return;
    this.set({ phase: "connecting", problem: null });
    if ((await this.media.askForMic()) !== "granted") return this.backToNotice("mic");
    if (this.over) return;
    try {
      if (this.state.monitored) await this.api.noticeHeard(callId);
      if (Date.now() - this.pass.at > this.limits.passMs) this.pass = { ...(await this.api.renew(callId)), at: Date.now() };
      if (this.over) return;
      await this.media.open(this.pass.roomUrl, this.pass.roomToken, {
        otherSide: (here) => this.otherSide(here),
        reconnecting: () => {
          if (this.over) return;
          this.set({ link: "reconnecting" });
          this.later("reconnect", this.limits.reconnectMs, () => void this.finish("network"));
        },
        reconnected: () => { this.cancel("reconnect"); if (!this.over) this.set({ link: "ok" }); },
        closed: () => void this.closed(),
        quality: (quality) => { if (!this.over) this.set({ quality }); },
        micLost: () => { if (!this.over && this.state.micStarted && !this.state.muted) this.set({ muted: true, mutedBecause: "lost" }); },
      });
    } catch (e) {
      if (this.over || this.sessionOver(e)) return;
      this.pass.at = 0; // it may be spent: get another
      if (e instanceof ApiError && e.status === 409) return void this.finish("server");
      return this.backToNotice("connect");
    }
    if (this.over) return this.media.close();
    this.set({ phase: "talking" });
    if (!this.state.monitored) await this.startMic();
    void this.poll();
  }
  private backToNotice(problem: Problem) {
    if (!this.over) this.set({ phase: "notice", problem });
  }

  /** The person agreed to this when they pressed Call. Out of sight, it stays off. */
  private async startMic() {
    if (this.over || this.starting || this.state.micStarted) return;
    this.starting = true;
    try {
      if (!this.away) await this.media.mute(false);
      if (this.over) return;
      this.set({ micStarted: true }); // said only once it is true
      if (this.away) await this.leftScreen();
    } catch {
      if (!this.over) this.set({ micStarted: true, muted: true, mutedBecause: "lost" });
    } finally {
      this.starting = false;
    }
  }

  private otherSide(here: boolean) {
    if (this.over) return;
    if (here) {
      this.cancel("left");
      this.set({ otherSide: "here", startedAt: this.state.startedAt ?? Date.now() });
    } else if (this.state.otherSide === "here") {
      this.set({ otherSide: "left" });
      this.later("left", this.limits.leftMs, () => void this.finish("other_left"));
    }
  }

  /** The room closed. The server knows why. */
  private async closed() {
    if (this.over || !this.callId) return;
    this.set({ link: "reconnecting" });
    const ask = () => (this.callId ? this.api.status(this.callId).catch(() => null) : Promise.resolve(null));
    let now = await ask();
    if (now && !now.ended && now.monitoring !== "failed") { // the room can close just before the server records why
      await new Promise((done) => setTimeout(done, this.limits.quickMs));
      now = await ask();
    }
    await this.finish(now ? this.reason(now.monitoring === "failed", now.secondsLeft) : "network");
  }
  private reason(failed: boolean, secondsLeft: number): EndReason {
    return failed ? "monitoring" : secondsLeft <= 0 ? "time" : "server";
  }

  private async poll() {
    if (this.over || !this.callId) return;
    try {
      const now = await this.api.status(this.callId);
      if (this.over) return;
      if (now.ended || now.monitoring === "failed") return void this.finish(this.reason(now.monitoring === "failed", now.secondsLeft));
      this.set({ monitoring: now.monitoring, monitored: now.monitored, endsAt: Date.now() + now.secondsLeft * 1000 });
      if (now.monitoring === "monitored") await this.startMic();
    } catch (e) {
      if (this.over || this.sessionOver(e)) return;
      this.set({ monitoring: this.state.monitored ? "unknown" : this.state.monitoring }); // never repeat an old promise
    }
    const settled = this.state.monitoring === "monitored" || this.state.monitoring === "private";
    this.later("poll", settled ? this.limits.slowMs : this.limits.quickMs, () => void this.poll());
  }

  async mute(on: boolean) {
    if (this.state.phase !== "talking" || !this.state.micStarted) return;
    if (!on && this.state.mutedBecause === "lost" && (await this.media.askForMic()) !== "granted") return;
    try {
      await this.media.mute(on);
      this.set({ muted: on, mutedBecause: null });
    } catch {
      this.set({ muted: true, mutedBecause: "lost" });
    }
  }
  async speaker(on: boolean) {
    if (!this.media.speaker) return;
    await this.media.speaker(on).then(() => this.set({ speaker: on }), () => {});
  }
  /** Out of sight, the microphone is off. Coming back does not switch it on. */
  async leftScreen() {
    this.away = true;
    if (this.state.phase !== "talking" || !this.state.micStarted || this.state.muted) return;
    this.set({ muted: true, mutedBecause: "away" });
    // If it cannot be switched off, the call must not go on out of sight.
    await this.media.mute(true).catch(() => this.finish("network"));
  }
  returned() { this.away = false; }

  /** One ID for each press, kept for every retry, so that one press is one alert. */
  async help() {
    if (!this.callId || this.over || this.state.help === "sending" || this.state.help === "sent") return;
    this.helpId ??= this.newId();
    this.set({ help: "sending" });
    try {
      await this.api.help(this.callId, this.helpId);
      this.helpId = null;
      this.set({ help: "sent" });
      this.later("help", this.limits.helpAgainMs, () => this.set({ help: "idle" }));
    } catch (e) {
      if (!this.sessionOver(e)) this.set({ help: "failed" });
    }
  }

  private sessionOver(e: unknown): boolean {
    if (!(e instanceof ApiError) || e.status !== 401) return false;
    void this.finish("session");
    return true;
  }
  /** True if the server confirmed that the call is over. */
  private async tellServer(): Promise<boolean> {
    try {
      if (this.callId) await this.api.end(this.callId);
      return true;
    } catch {
      return false;
    }
  }

  async finish(reason: EndReason) {
    if (this.over) return;
    const { startedAt } = this.state;
    const seconds = startedAt ? Math.round((Date.now() - startedAt) / 1000) : null;
    Object.keys(this.timers).forEach((name) => this.cancel(name));
    this.set({ phase: "ending", problem: null });
    await this.media.close().catch(() => {});
    const confirmed = await this.tellServer();
    this.pass = null;
    this.set({ phase: "ended", end: { reason, seconds, confirmed } });
  }
}
