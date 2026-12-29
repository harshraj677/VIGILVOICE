import { AndroidAudioTypePresets, AudioSession, registerGlobals } from "@livekit/react-native";
import type { RemoteTrack } from "livekit-client";
import { PermissionsAndroid } from "react-native";
import type { Mic } from "./types";

export function setUp() { registerGlobals(); }
export async function askForMic(): Promise<Mic> {
  const answer = await PermissionsAndroid.request("android.permission.RECORD_AUDIO");
  return answer === "granted" ? "granted" : "denied";
}
export async function startAudio() {
  // The wired handset first: it is clearer and more private than the loudspeaker.
  await AudioSession.configureAudio({ android: {
    preferredOutputList: ["headset", "earpiece", "speaker"], audioTypeOptions: AndroidAudioTypePresets.communication } });
  await AudioSession.startAudioSession();
}
export async function stopAudio() { await AudioSession.stopAudioSession(); }
export function play(_: RemoteTrack) {} // the native library plays it
export function stopPlaying(_: RemoteTrack) {}
export const speaker = async (on: boolean) => {
  const outputs = await AudioSession.getAudioOutputs();
  await AudioSession.selectAudioOutput(on ? "speaker" : outputs.includes("headset") ? "headset" : "earpiece");
};
