// DEMO DATA. Invented people, no network, no microphone and no call. The app shows a
// banner on every screen while this is in use, and a production build refuses it.
import type { CallStatus, Device, DeviceApi, NewCall } from "./device";
import { ApiError } from "./http";

export const DEMO = { code: "12345678", prisonerNo: "DEMO-1", pin: "000000" };
const pause = () => new Promise((done) => setTimeout(done, 300));

export class DemoDevice implements DeviceApi {
  private device: Device | null = null;
  private signedIn = false;
  private began = 0;
  private monitored = true;
  private open = false;

  use(device: Device | null) { this.device = device; }
  async ready() { return true; }
  async enrol(code: string) {
    await pause();
    if (code !== DEMO.code) throw new ApiError(401, "That code is not valid.", "code_refused");
    return { deviceId: "demo", deviceKey: "demo", deviceName: "Demo device" };
  }
  async signIn(prisonerNo: string, pin: string) {
    await pause();
    if (!this.device) throw new ApiError(401, "This device is not registered.", "device_unknown");
    if (prisonerNo !== DEMO.prisonerNo || pin !== DEMO.pin)
      throw new ApiError(401, "The number or PIN is not right.", "sign_in_refused");
    this.signedIn = true;
    return {
      sessionToken: "demo", expiresInSeconds: 900,
      contacts: [
        { contactId: "demo-1", relation: "mother", phoneEnding: "0001", private: false },
        { contactId: "demo-2", relation: "advocate", phoneEnding: "0002", private: true },
      ],
    };
  }
  async signOut() { this.signedIn = false; }
  async call(contactId: string): Promise<NewCall> {
    await pause();
    if (!this.signedIn) throw new ApiError(401, "Sign in again.", "session_ended");
    this.monitored = contactId !== "demo-2";
    this.began = 0;
    this.open = true;
    return { callId: "demo-call", monitored: this.monitored, ...(await this.renew()) };
  }
  async renew() { return { roomToken: "demo", roomUrl: "demo:", roomTokenExpiresInSeconds: 120 }; }
  async noticeHeard() { await pause(); }
  async status(): Promise<CallStatus> {
    this.began ||= Date.now();
    const seconds = (Date.now() - this.began) / 1000;
    const ready = seconds > 4;
    return {
      status: ready ? "active" : "waiting", monitored: this.monitored,
      monitoring: this.monitored ? (ready ? "monitored" : "pending") : "private",
      secondsLeft: Math.round(600 - seconds), otherSideNotice: ready, ended: !this.open,
    };
  }
  async help() { await pause(); }
  async end() {
    this.open = false;
    return { durationSec: this.began ? Math.round((Date.now() - this.began) / 1000) : null };
  }
}
