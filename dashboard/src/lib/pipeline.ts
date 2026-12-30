// What each part of a live call is doing, in words an officer knows. Tested without a screen.
import type { Pipeline, SideStatus } from "@/lib/api/types";
import { providerLabel, words, type MonitoringView } from "@/lib/format";

type View = Pick<MonitoringView, "label" | "detail" | "tone">;
const REASONS: Record<string, string> = {
  no_key: "No AI provider key is set on the server.",
  switched_off: "Live transcription is switched off on the server.",
  auth: "The AI provider refused the key. Its key, billing or project must be checked.",
  credits: "The AI provider account has no credit left.",
  rate_limited: "The AI provider limits the requests just now.",
  budget_exhausted: "The transcription limit set for this service is used up.",
  refused: "The AI provider refused the audio or the settings.",
  model: "The AI provider does not know the model that is set.",
  transient: "The AI provider did not answer. It is tried again.",
  transcription_failed: "The AI provider did not answer. It is tried again.",
  transcription_unavailable: "The AI provider is not available.",
  not_permitted: "Transcription of this call is not permitted.",
  not_monitored: "This call is not monitored.",
  schema: "The AI model's answers could not be used.",
};
/** A fixed code from the backend, with anything after the colon left out. */
export const providerReason = (code: string | null | undefined) =>
  code ? REASONS[code.split(":")[0]!] ?? `${words(code.split(":")[0]!)}.` : null;

export function stageView(s: Pick<SideStatus, "stage" | "reason" | "lastSoundAt">): View {
  const why = providerReason(s.reason);
  switch (s.stage) {
    case "transcribing": return { label: "Transcribing", detail: "Audio arrives and words come back.", tone: "good" };
    case "receiving_audio": return { label: "Receiving audio", detail: s.lastSoundAt ? "Audio arrives. No words in the last 30 seconds." : "Audio arrives, but only silence so far.", tone: "good" };
    case "no_audio": return { label: "No audio received", detail: "This side is on the line, but no sound reaches the service.", tone: "bad" };
    case "provider_unavailable": return { label: "Provider unavailable", detail: `Audio arrives but is not transcribed. ${why ?? ""}`.trim(), tone: "bad" };
    case "reconnecting": return { label: "Reconnecting", detail: why ?? "The AI provider is tried again.", tone: "wait" };
    case "waiting_for_authorisation": return { label: "Waiting for authorisation", detail: "No audio is taken until both sides have heard the monitoring notice.", tone: "wait" };
    case "connecting": return { label: "Connecting", detail: "This side has not joined yet, or capture is starting.", tone: "wait" };
    case "disconnected": return { label: "Disconnected", detail: "This side left the call.", tone: "bad" };
    case "session_ended": return { label: "Session ended", detail: "The call is over.", tone: "quiet" };
    case "private": return { label: "Private", detail: "Nothing is taken from a private call.", tone: "quiet" };
    default: return { label: "Not known", detail: "The live worker has not reported for some seconds.", tone: "wait" };
  }
}

export function partsView(p: Pick<Pipeline, "bridge" | "room" | "detection" | "sides" | "provider">): [string, View][] {
  const bridge: View = p.bridge.state === "running"
    ? p.bridge.exchange ? { label: "Connected", detail: `${p.sides.filter((s) => s.onBridge).length} of 2 phones on this call`, tone: "good" } : { label: "No exchange", detail: "The bridge runs but has lost the phone exchange.", tone: "bad" }
    : p.bridge.state === "offline" ? { label: "Not running", detail: "The bridge stopped reporting.", tone: "bad" }
      : { label: "Not known", detail: "This bridge does not report its state.", tone: "quiet" };
  const room = ({
    connected: ["Connected", "The live worker is in the room.", "good"], connecting: ["Connecting", "The live worker is joining.", "wait"],
    waiting: ["Waiting for authorisation", "The worker joins after both notices.", "wait"], no_worker: ["No worker", "No live worker is running.", "bad"],
    ended: ["Session ended", "", "quiet"], private: ["Private", "No worker joins a private call.", "quiet"],
  } as const)[p.room] ?? ["Not known", "", "quiet"] as const;
  const name = p.provider ? providerLabel(p.provider.name) : "Speech service";
  const any = (state: string) => p.sides.some((s) => s.session === state);
  const cause = p.sides.map((s) => s.reason).find(Boolean) ?? null;
  // Connected only when it answered that a session began, which also means that it took the key.
  const speech: View = any("stopped") || any("off")
    ? { label: cause?.startsWith("auth") ? "Authentication failed" : "Not available", detail: providerReason(cause) ?? "", tone: "bad" }
    : any("retrying") ? { label: "Reconnecting", detail: providerReason(cause) ?? "It is tried again.", tone: "wait" }
      : any("open") ? { label: "Connected", detail: `${p.sides.filter((s) => s.session === "open").length} of 2 sessions open (${p.provider?.model ?? ""})`, tone: "good" }
        : { label: "No session", detail: "It is opened when the first sound arrives.", tone: "quiet" };
  const d = p.detection;
  const detection: View = ({
    running: { label: d.failed ? "Partly failed" : "Running", detail: d.failed ? `${d.failed} part${d.failed === 1 ? "" : "s"} of this call could not be analysed. ${providerReason(d.reason) ?? ""}`.trim() : d.lastFinishedAt ? "This call is being analysed." : "Waiting for words to analyse.", tone: d.failed ? "bad" : "good" },
    offline: { label: "Not running", detail: "The detection worker has stopped. No AI alerts are made.", tone: "bad" },
    switched_off: { label: "Switched off", detail: "AI detection is off on the server. No AI alerts are made.", tone: "bad" },
    no_key: { label: "Provider unavailable", detail: "No AI provider key is set on the server.", tone: "bad" },
  } as Record<string, View>)[d.state] ?? { label: "Not known", detail: "No detection worker has reported.", tone: "wait" };
  return [["SIP bridge", bridge], ["LiveKit room", { label: room[0], detail: room[1], tone: room[2] }], [name, speech], ["AI detection", detection]];
}

const NOTICED: Record<string, string> = { code_word: "Listed code word", harm: "Words of harm", intimidation: "Words that intimidate", weapon: "Weapon to be brought or used" };
export const noticedLabel = (kind: string) => NOTICED[kind] ?? words(kind);

/** Why there are no words yet, for both sides together. */
export function silenceView(p: Pick<Pipeline, "sides"> | null): string {
  if (!p) return "Words appear a few seconds after they are spoken, once capture is confirmed.";
  const seen = p.sides.map((s) => ({ s, v: stageView(s) }));
  const bad = seen.find((x) => x.v.tone === "bad") ?? seen.find((x) => x.v.tone === "wait");
  return bad ? `${bad.v.label}. ${bad.v.detail}` : "Audio arrives from both sides. Words appear a few seconds after they are spoken.";
}

export const seconds = (ms: number) => (ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`);
