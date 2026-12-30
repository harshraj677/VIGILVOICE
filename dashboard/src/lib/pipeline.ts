// What each part of a live call is doing, in words an officer knows. Tested without a screen.
import type { Pipeline, SideStatus } from "@/lib/api/types";
import { providerLabel, words, type MonitoringView } from "@/lib/format";
import { label, phrase, type Lang, type Phrase } from "@/lib/i18n";

type View = Pick<MonitoringView, "label" | "detail" | "tone">;
const REASONS: Record<string, Phrase> = {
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
export const providerReason = (code: string | null | undefined, lang: Lang = "en") => {
  const kind = code?.split(":")[0]?.replace(/^sarvam_/, "");
  return kind ? REASONS[kind] ? phrase(lang, REASONS[kind]!) : phrase(lang, "{reason}.", { reason: label(lang, words(kind)) }) : null;
};
const viewIn = (lang: Lang) => (name: Phrase, detail: Phrase | null, tone: View["tone"], values?: Record<string, string | number>): View =>
  ({ label: phrase(lang, name), detail: detail ? phrase(lang, detail, values) : "", tone });

export function stageView(s: Pick<SideStatus, "stage" | "reason" | "lastSoundAt">, lang: Lang = "en"): View {
  const why = providerReason(s.reason, lang);
  const view = viewIn(lang);
  switch (s.stage) {
    case "transcribing": return view("Transcribing", "Audio arrives and words come back.", "good");
    case "receiving_audio": return view("Receiving audio", s.lastSoundAt ? "Audio arrives. No words in the last 30 seconds." : "Audio arrives, but only silence so far.", "good");
    case "no_audio": return view("No audio received", "This side is on the line, but no sound reaches the service.", "bad");
    case "provider_unavailable": return { ...view("Provider unavailable", null, "bad"), detail: `${phrase(lang, "Audio arrives but is not transcribed.")} ${why ?? ""}`.trim() };
    case "reconnecting": return { ...view("Reconnecting", null, "wait"), detail: why ?? phrase(lang, "The AI provider is tried again.") };
    case "waiting_for_authorisation": return view("Waiting for authorisation", "No audio is taken until both sides have heard the monitoring notice.", "wait");
    case "connecting": return view("Connecting", "This side has not joined yet, or capture is starting.", "wait");
    case "disconnected": return view("Disconnected", "This side left the call.", "bad");
    case "session_ended": return view("Session ended", "This call is over.", "quiet");
    case "private": return view("Private", "Nothing is taken from a private call.", "quiet");
    default: return view("Not known", "The live worker has not reported for some seconds.", "wait");
  }
}

const ROOMS: Record<string, [Phrase, Phrase | null, View["tone"]]> = {
  connected: ["Connected", "The live worker is in the room.", "good"], connecting: ["Connecting", "The live worker is joining.", "wait"],
  waiting: ["Waiting for authorisation", "The worker joins after both notices.", "wait"], no_worker: ["No worker", "No live worker is running.", "bad"],
  ended: ["Session ended", null, "quiet"], private: ["Private", "No worker joins a private call.", "quiet"],
};
export function partsView(p: Pick<Pipeline, "bridge" | "room" | "detection" | "sides" | "provider">, lang: Lang = "en"): [string, View][] {
  const view = viewIn(lang);
  const bridge = p.bridge.state === "running"
    ? p.bridge.exchange ? view("Connected", "{n} of 2 phones on this call", "good", { n: p.sides.filter((s) => s.onBridge).length }) : view("No exchange", "The bridge runs but has lost the phone exchange.", "bad")
    : p.bridge.state === "offline" ? view("Not running", "The bridge stopped reporting.", "bad") : view("Not known", "This bridge does not report its state.", "quiet");
  const room = view(...(ROOMS[p.room] ?? ["Not known", null, "quiet"] as [Phrase, null, View["tone"]]));
  const name = p.provider ? providerLabel(p.provider.name) : phrase(lang, "Speech service");
  const any = (state: string) => p.sides.some((s) => s.session === state);
  const cause = p.sides.map((s) => s.reason).find(Boolean) ?? null;
  const why = providerReason(cause, lang);
  // Connected only when it answered that a session began, which also means that it took the key.
  const speech = any("stopped") || any("off")
    ? { ...view(cause?.replace(/^sarvam_/, "").startsWith("auth") ? "Authentication failed" : "Not available", null, "bad"), detail: why ?? "" }
    : any("retrying") ? { ...view("Reconnecting", null, "wait"), detail: why ?? phrase(lang, "It is tried again.") }
      : any("open") ? view("Connected", "{n} of 2 sessions open ({model})", "good", { n: p.sides.filter((s) => s.session === "open").length, model: p.provider?.model ?? "" })
        : view("No session", "It is opened when the first sound arrives.", "quiet");
  const d = p.detection;
  const running = d.failed
    ? { ...view("Partly failed", null, "bad"), detail: `${phrase(lang, d.failed === 1 ? "{n} part of this call could not be analysed." : "{n} parts of this call could not be analysed.", { n: d.failed })} ${providerReason(d.reason, lang) ?? ""}`.trim() }
    : view("Running", d.lastFinishedAt ? "This call is being analysed." : "Waiting for words to analyse.", "good");
  const detection = d.state === "running" ? running
    : d.state === "offline" ? view("Not running", "The detection worker has stopped. No AI alerts are made.", "bad")
      : d.state === "switched_off" ? view("Switched off", "AI detection is off on the server. No AI alerts are made.", "bad")
        : d.state === "no_key" ? view("Provider unavailable", "No AI provider key is set on the server.", "bad")
          : view("Not known", "No detection worker has reported.", "wait");
  return [[phrase(lang, "SIP bridge"), bridge], [phrase(lang, "LiveKit room"), room], [name, speech], [phrase(lang, "AI detection"), detection]];
}

const NOTICED: Record<string, Phrase> = { code_word: "Listed code word", harm: "Words of harm", intimidation: "Words that intimidate", weapon: "Weapon to be brought or used" };
export const noticedLabel = (kind: string) => NOTICED[kind] ?? words(kind);

/** Why there are no words yet, for both sides together. */
export function silenceView(p: Pick<Pipeline, "sides"> | null, lang: Lang = "en"): string {
  if (!p) return phrase(lang, "Words appear a few seconds after they are spoken, once capture is confirmed.");
  const seen = p.sides.map((s) => stageView(s, lang));
  const bad = seen.find((v) => v.tone === "bad") ?? seen.find((v) => v.tone === "wait");
  return bad ? `${phrase(lang, "{reason}.", { reason: bad.label })} ${bad.detail}` : phrase(lang, "Audio arrives from both sides. Words appear a few seconds after they are spoken.");
}

export const seconds = (ms: number, lang: Lang = "en") => (ms < 1000 ? phrase(lang, "{n} ms", { n: Math.round(ms) }) : phrase(lang, "{n} s", { n: (ms / 1000).toFixed(1) }));
