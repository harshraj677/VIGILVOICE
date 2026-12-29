// The device API of REST_API_CONTRACTS.md. What the contract lacks is marked PROPOSED.
import { Http, need } from "./http";

export interface Device { deviceId: string; deviceKey: string; deviceName: string }
export interface Contact { contactId: string; relation: string; phoneEnding: string; private: boolean }
export interface SignedIn { sessionToken: string; expiresInSeconds: number; contacts: Contact[] }
export interface RoomPass { roomToken: string; roomUrl: string; roomTokenExpiresInSeconds: number }
export interface NewCall extends RoomPass { callId: string; monitored: boolean }
/** What the server says about monitoring. The app never works it out itself. */
export type Monitoring = "private" | "pending" | "monitored" | "unmonitored" | "failed" | "ended";
export interface CallStatus {
  status: "waiting" | "ready" | "active" | "ending" | "ended"; monitored: boolean; monitoring: Monitoring;
  secondsLeft: number; otherSideNotice: boolean; ended: boolean;
}

export interface DeviceApi {
  ready(): Promise<boolean>;
  enrol(code: string): Promise<Device>; // PROPOSED
  use(device: Device | null): void;
  signIn(prisonerNo: string, pin: string): Promise<SignedIn>;
  signOut(): Promise<void>; // PROPOSED
  call(contactId: string): Promise<NewCall>;
  renew(callId: string): Promise<RoomPass>; // PROPOSED
  status(callId: string): Promise<CallStatus>; // PROPOSED
  noticeHeard(callId: string): Promise<void>;
  help(callId: string, eventId: string): Promise<void>; // the eventId is PROPOSED
  end(callId: string): Promise<{ durationSec: number | null }>;
}

export class RealDevice implements DeviceApi {
  private device: Device | null = null;
  private token: string | null = null; // in memory only
  private http: Http;

  constructor(base: string, http?: Http) {
    this.http = http ?? new Http(base, () => ({
      ...(this.device ? { "x-device-id": this.device.deviceId, "x-device-key": this.device.deviceKey } : {}),
      ...(this.token ? { authorization: `Bearer ${this.token}` } : {}),
    }));
  }
  use(device: Device | null) { this.device = device; this.token = null; }
  ready() { return this.http.ask("/v1/ready").then(() => true, () => false); }
  async enrol(code: string) {
    return need(await this.http.ask<Device>("/v1/device/enrol", { method: "POST", body: { code } }), "deviceId", "deviceKey");
  }
  async signIn(prisonerNo: string, pin: string) {
    this.token = null;
    const s = need(await this.http.ask<SignedIn>("/v1/device/session", { method: "POST", body: { prisonerNo, pin } }),
      "sessionToken", "contacts");
    this.token = s.sessionToken;
    return s;
  }
  async signOut() {
    if (!this.token) return;
    const bearer = { authorization: `Bearer ${this.token}` };
    this.token = null; // the device forgets first, whatever the server answers
    await this.http.ask("/v1/device/session/end", { method: "POST", headers: bearer });
  }
  async call(contactId: string) {
    return need(await this.http.ask<NewCall>("/v1/device/calls", { method: "POST", body: { contactId } }),
      "callId", "monitored", "roomToken", "roomUrl");
  }
  async renew(callId: string) {
    return need(await this.http.ask<RoomPass>(`/v1/device/calls/${callId}/token`, { method: "POST", repeat: true }), "roomToken", "roomUrl");
  }
  async status(callId: string) {
    return need(await this.http.ask<CallStatus>(`/v1/device/calls/${callId}`), "status", "monitoring");
  }
  async noticeHeard(callId: string) {
    await this.http.ask(`/v1/device/calls/${callId}/notice-ack`, { method: "POST", body: { side: "inmate" }, repeat: true });
  }
  async help(callId: string, eventId: string) {
    await this.http.ask(`/v1/device/calls/${callId}/help`, { method: "POST", body: { eventId }, repeat: true });
  }
  async end(callId: string) {
    return (await this.http.ask<{ durationSec: number | null } | null>(`/v1/device/calls/${callId}/end`,
      { method: "POST", repeat: true })) ?? { durationSec: null };
  }
}
