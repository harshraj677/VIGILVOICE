// The web. Android uses platform.android.ts.
import type { RemoteTrack } from "livekit-client";
import type { Mic } from "./types";

export function setUp() {}
export async function askForMic(): Promise<Mic> {
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    stream.getTracks().forEach((t) => t.stop());
    return "granted";
  } catch {
    return "denied";
  }
}
export async function startAudio() {}
export async function stopAudio() {
  document.querySelectorAll("audio[data-call]").forEach((a) => a.remove());
}
export function play(track: RemoteTrack) {
  const element = track.attach();
  element.dataset.call = "";
  document.body.append(element);
}
export function stopPlaying(track: RemoteTrack) { track.detach().forEach((e) => e.remove()); }
export const speaker: ((on: boolean) => Promise<void>) | null = null;
