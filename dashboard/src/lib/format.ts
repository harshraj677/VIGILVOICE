import type { AlertStatus, Finding, HistoryEntry, LiveEvent, LiveSession, Severity } from "@/lib/api/types";
import { label, phrase, type Lang, type Phrase, type Values } from "@/lib/i18n";

const IST = "Asia/Kolkata";
const each = <V,>(make: (locale: string) => V) => { const made = new Map<Lang, V>(); return (l: Lang) => { let v = made.get(l); if (!v) made.set(l, v = make(`${l}-IN`)); return v; }; };
const dateTime = each((locale) => new Intl.DateTimeFormat(locale, { timeZone: IST, day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false, numberingSystem: "latn" }));
/** Day, month, year in the order that all three languages use. Browsers write "ಡಿಸೆಂ 30,2026" for Kannada. */
const inOrder = (f: Intl.DateTimeFormat, at: Date) => {
  const p = Object.fromEntries(f.formatToParts(at).map((x) => [x.type, x.value]));
  return `${p.day} ${p.month} ${p.year}, ${p.hour}:${p.minute}`;
};
const clock = new Intl.DateTimeFormat("en-IN", { timeZone: IST, hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
const dayKey = new Intl.DateTimeFormat("en-CA", { timeZone: IST, year: "numeric", month: "2-digit", day: "2-digit" });

export const when = (iso: string | null | undefined, lang: Lang = "en") => (iso ? `${inOrder(dateTime(lang), new Date(iso))} IST` : phrase(lang, "Not recorded"));
export const timeOfDay = (iso: string) => clock.format(new Date(iso));
/** The calendar day in India, as YYYY-MM-DD. */
export const istDay = (at: string | Date) => dayKey.format(typeof at === "string" ? new Date(at) : at);
export const shortDay = (day: string, lang: Lang = "en") =>
  new Intl.DateTimeFormat(`${lang}-IN`, { timeZone: "UTC", day: "numeric", month: "short", numberingSystem: "latn" }).format(new Date(`${day}T00:00:00Z`));

export function ago(iso: string, now = Date.now(), lang: Lang = "en"): string {
  const s = Math.max(0, Math.round((now - Date.parse(iso)) / 1000));
  if (s < 60) return phrase(lang, "just now");
  if (s < 3600) return phrase(lang, "{n} min ago", { n: Math.floor(s / 60) });
  if (s < 86400) return phrase(lang, "{n} h ago", { n: Math.floor(s / 3600) });
  return phrase(lang, "{n} d ago", { n: Math.floor(s / 86400) });
}
/** A position in a call: 0:07, 12:30, 1:02:03. */
export function position(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "–:––";
  const s = Math.floor(ms / 1000);
  const tail = `${String(s % 60).padStart(2, "0")}`;
  const m = Math.floor(s / 60);
  return m < 60 ? `${m}:${tail}` : `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}:${tail}`;
}
/** When words were said: "0:03 to 0:05". Estimated times are marked. */
export function timeSpan(w: { startMs: number; endMs: number; timing: string }, lang: Lang = "en"): string {
  const [from, to] = [position(w.startMs), position(w.endMs)];
  return `${w.timing === "estimated" ? "≈ " : ""}${from === to ? from : phrase(lang, "{from} to {to}", { from, to })}`;
}
export const shortId = (id: string) => id.slice(0, 8);

export const words = (value: string) => {
  const text = value.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
};
const WAITING: Record<string, Phrase> = {
  transcription_off: "Transcription of recordings is switched off in the backend settings.",
  ffmpeg_missing: "The upload worker cannot go on: the audio converter (ffmpeg) was not found on the server.",
  service_refused: "The upload worker cannot go on: the speech service refuses it. Its key, billing or model needs to be checked.",
  worker_not_running: "The upload worker is not running.",
};
/** What a queued recording waits for. Nothing is lost: it is taken up once the cause is fixed. */
export const waitingText = (reason: string | null, lang: Lang = "en") => (reason
  ? `${WAITING[reason] ? phrase(lang, WAITING[reason]!) : `${words(reason)}.`} ${phrase(lang, "Tell an administrator. The recording is kept and is transcribed once this is fixed.")}`
  : phrase(lang, "Waiting for its turn, or for the next try. This page keeps checking."));
const FAILED: Record<string, Phrase> = {
  unreadable_audio: "The audio could not be read. Upload the file again.",
  unsupported_format: "The file format is not supported.",
  original_missing: "The stored file is missing.",
  original_hash_mismatch: "The stored file is not the one that was uploaded.",
  queue_unavailable: "It could not be queued.",
  rejected_audio: "The speech service refused this audio.",
  invalid_response: "The speech service gave an answer that could not be used.",
  timeout: "The speech service did not answer in time.",
  transient: "The speech service was not available, after several tries.",
  rate_limited: "The speech service limited the requests, after several tries.",
  attempts_spent: "All tries were used.",
};
/** Why a transcription failed. The code of the run says more than the call's own. */
export function failureText(call: string | null, run: string | null | undefined, lang: Lang = "en"): string {
  const code = call && call !== "transcription_failed" ? call : run;
  if (!code) return phrase(lang, "No reason was recorded.");
  return FAILED[code] ? phrase(lang, FAILED[code]!) : phrase(lang, "{reason}.", { reason: label(lang, words(code)) });
}
const LABELS: Record<string, string> = {
  threat: "Possible threat", abuse: "Possible abuse", coercion: "Possible coercion",
  planned_violence: "Possible planned violence", escape: "Possible escape planning",
  prohibited_activity: "Possible prohibited activity", distress: "Possible distress, check on wellbeing",
  help_request: "Help requested", code_word: "Listed code word said", other: "Other",
};
export const categoryLabel = (c: string) => LABELS[c] ?? words(c);
/** For charts and filters, where "possible" would repeat on every line. */
export const categoryShort = (c: string) =>
  ({ threat: "Threat", abuse: "Abuse", coercion: "Coercion", planned_violence: "Planned violence", escape: "Escape planning",
    prohibited_activity: "Prohibited activity", distress: "Distress", help_request: "Help request", code_word: "Code word", other: "Other" })[c] ?? words(c);
export const severityLabel = (s: Severity) => words(s);
export const statusLabel = (s: string) =>
  ({ open: "Pending review", resolved: "Reviewed", dismissed: "Reviewed, false alarm" })[s] ?? words(s);
export const incidentStatusLabel = (s: string) => words(s);
export const assessmentLabel = (a: string) =>
  ({ confirmed: "Officer confirmed the concern", unclear: "Officer could not tell", false_alarm: "Officer dismissed as a false alarm" })[a] ?? words(a);
export const sideLabel = (channel: string | null | undefined) =>
  channel === "inmate" ? "Prisoner" : channel === "outside" ? "Outside party" : "Speaker not identified";
/** A side of a live call, or the label that the speech service gave a voice. */
export const speakerLabel = (id: string | null | undefined) => (id && id !== "inmate" && id !== "outside" && id !== "unknown" ? id : sideLabel(id));
const INDICATORS: Record<string, Phrase> = {
  targeted_person: "Aimed at a person", intent_to_harm: "Harm meant or hinted", weapon: "Weapon",
  planned_confrontation: "Planned confrontation", future_timing: "A time is given", intimidation: "Intimidation",
  condition: "A condition (\"if you do not...\")", repeated_intimidation: "Repeated intimidation",
};
export const indicatorLabel = (kind: string) => INDICATORS[kind] ?? words(kind);
/** What to say beside the harmless reading, or in its place. It counts as supported only if the transcript was quoted for it. */
export function innocentNote(f: Pick<Finding, "innocentReading" | "innocentReadingSupported" | "foundBy">): Phrase | null {
  if (f.innocentReading) return f.innocentReadingSupported || f.foundBy === "dictionary" ? null : "The AI quoted nothing from the call for this.";
  if (f.foundBy === "dictionary") return "The words may have been meant in their usual sense.";
  if (f.foundBy === "rules") return "Not assessed. Word patterns raised this, and the AI model did not. Read the lines around it.";
  return "The AI found no words in the transcript that support a harmless reading. Listen to the call and judge for yourself.";
}
export const languageLabel = (tag: string | null | undefined, lang: Lang = "en") => {
  if (!tag) return phrase(lang, "Language not identified");
  try { return new Intl.DisplayNames([lang], { type: "language" }).of(tag) ?? tag; } catch { return tag; }
};

export interface MonitoringView { label: string; detail: string; tone: "good" | "wait" | "bad" | "quiet" }
/** Only `monitored` may ever read as monitored. */
export function monitoringView(s: Pick<LiveSession, "monitoring" | "missingAudio">, lang: Lang = "en"): MonitoringView {
  const view = (name: Phrase, detail: Phrase, tone: MonitoringView["tone"], values?: Values) => ({ label: phrase(lang, name), detail: phrase(lang, detail, values), tone });
  switch (s.monitoring) {
    case "monitored":
      return s.missingAudio.length
        ? view("Partly captured", "No audio is being captured from: {sides}.", "bad", { sides: sides(s.missingAudio, lang) })
        : view("Monitored", "Both sides are being captured.", "good");
    case "pending": return view("Not monitored yet", "Waiting for the notice or for capture to be confirmed.", "wait");
    case "private": return view("Private", "A privileged call. It is never captured, transcribed or listened to.", "quiet");
    case "ended": return view("Ended", "This call is over.", "quiet");
    case "failed": return view("Capture failed", "This call is not being monitored.", "bad");
    default: return s.missingAudio.length ? view("Not monitored", "No audio arrives from: {sides}.", "bad", { sides: sides(s.missingAudio, lang) }) : view("Not monitored", "Nothing is capturing this call.", "bad");
  }
}
const sides = (all: readonly string[], lang: Lang) => all.map((x) => label(lang, sideLabel(x))).join(", ");

const REASONS: Record<string, Phrase> = {
  ended_by_officer: "Ended by an officer", party_left: "One side hung up and did not come back", expired: "The time limit was reached",
  room_closed: "The call's room was closed", no_audio: "No audio arrived from one side", worker_lost: "The live worker stopped",
  worker_stopped: "The live worker was shut down", no_worker: "No live worker was running", capture_not_started: "Capture did not start in time",
  capture_start_failed: "Capture could not start", recording_failed: "The recording could not be written", abandoned: "The live worker gave the call up",
  recording_cut_short: "The recording is incomplete", capture_failed: "Capture failed",
};
export const reasonLabel = (code: string, lang: Lang = "en") => label(lang, REASONS[code] ?? words(code));

/** The state of a call as a whole. Only `monitoringView` may say that it is monitored. */
export function callView(s: Pick<LiveSession, "status" | "monitored" | "monitoring" | "missingAudio" | "failure" | "endReason" | "captureStartedAt" | "participants">, lang: Lang = "en"): MonitoringView {
  const p = (text: Phrase, values?: Values) => phrase(lang, text, values);
  const because = (code: string) => p("{reason}.", { reason: reasonLabel(code, lang) });
  if (s.failure) return { label: p("Failed"), detail: `${p(s.status === "ended" ? "This call was ended because it could not be monitored." : "This call is being ended because it cannot be monitored.")} ${because(s.failure)}`, tone: "bad" };
  if (s.status === "ending") return { label: p("Ending"), detail: p("The last lines are being saved."), tone: "wait" };
  if (s.status === "ended") {
    const why = s.endReason ? because(s.endReason) : p("No reason was recorded.");
    return s.monitored && !s.captureStartedAt ? { label: p("Ended, never monitored"), detail: `${why} ${p("Nothing was captured.")}`, tone: "quiet" } : { label: p("Completed"), detail: why, tone: "quiet" };
  }
  const gone = s.participants.filter((x) => x.joins > 0 && !x.connected);
  if (gone.length && s.monitored) return { label: p("Disconnected"), detail: p(gone.length > 1 ? "Both sides left. The call ends by itself unless they come back." : "{side} left. The call ends by itself unless they come back.", { side: label(lang, sideLabel(gone[0]!.side)) }), tone: "bad" };
  return monitoringView(s, lang);
}

/** 0:07, 12:30. From the call's creation to its end, or to now. */
export const callLength = (s: Pick<LiveSession, "createdAt" | "endedAt">, now: number) =>
  position(Math.max(0, (s.endedAt ? Date.parse(s.endedAt) : now) - Date.parse(s.createdAt)));

/** Demos and tests answer with local stand-ins, whose model names say so (backend providers.py). */
export const isStandIn = (model: string | null | undefined) => Boolean(model?.includes("stand-in"));
const PROVIDERS: Record<string, string> = { google: "Google Gemini", sarvam: "Sarvam AI" };
export const providerLabel = (p: string) => PROVIDERS[p] ?? words(p);
/** Who transcribes a call, and whether that works. */
export function transcriptionView(s: Pick<LiveSession, "monitored" | "transcription" | "transcribedBy" | "status">, lang: Lang = "en"): { by: string; state: string; standIn: boolean; tone: MonitoringView["tone"] } {
  const by = [...new Set(s.transcribedBy.map((t) => providerLabel(t.provider)))].join(", ");
  const standIn = s.transcribedBy.some((t) => isStandIn(t.model));
  const finished = s.status === "ending" || s.status === "ended";
  const view = (state: Phrase, tone: MonitoringView["tone"]) => ({ by, state: phrase(lang, state), standIn, tone });
  if (!s.monitored) return view("None: a private call", "quiet");
  if (finished) return view(by ? "Finished" : "Not transcribed", "quiet");
  if (s.transcription === "ok") return view("Working", "good");
  if (s.transcription === "degraded") return view("Interrupted, trying again", "wait");
  if (s.transcription === "down") return view("Not working: words are missing", "bad");
  return s.transcribedBy.length ? view("Connecting", "wait") : view("Not started", "quiet");
}

const HEARD: Record<string, Phrase> = { ok: "Transcription is working", degraded: "Transcription is interrupted", down: "Transcription is not working" };
/** One line of a call's log, or null for what is shown elsewhere. */
export function eventLabel(e: LiveEvent, lang: Lang = "en"): string | null {
  const p = (text: Phrase, values?: Values) => phrase(lang, text, values);
  const side = label(lang, sideLabel(e.side ?? e.channel));
  switch (e.type) {
    case "session.started": return p("Call created");
    case "session.participant_joined": return p("{side} connected", { side });
    case "session.participant_left": return p("{side} disconnected", { side });
    case "session.error": return p("Error: {reason}", { reason: reasonLabel(e.code ?? "unknown", lang) });
    case "session.ended": return e.reason ? p("Call ended: {reason}", { reason: reasonLabel(e.reason, lang) }) : p("Call ended");
    case "transcript.gap": return `${p("Not transcribed from {from}", { from: position(e.startMs) })}${e.channel ? `, ${side}` : ""}${e.reason ? ` (${reasonLabel(e.reason, lang)})` : ""}`;
    case "session.status_changed":
      if (e.transcription) return HEARD[e.transcription] ? p(HEARD[e.transcription]!) : null;
      if (e.missingAudio?.length) return p("No audio arrives from: {sides}.", { sides: sides(e.missingAudio, lang) });
      if (e.status === "ready") return p("Both sides heard the notice");
      if (e.status === "active") return p(e.missingAudio ? "Capture confirmed for both sides" : "Capture started");
      return e.status === "ending" ? p("Ending") : null;
    default: return null;
  }
}

export const ACTIONS: Record<string, string> = {
  created: "Alert raised", severity_raised: "Severity raised", acknowledged: "Acknowledged", assigned: "Assigned",
  review_started: "Review started", evidence_viewed: "Evidence opened", note: "Remark added", escalated: "Escalated",
  resolved: "Resolved", dismissed: "Dismissed", incident_linked: "Added to an incident", updated: "Details changed",
  alert_linked: "Alert linked", status_changed: "Status changed",
};
export const historyLabel = (h: HistoryEntry, subject: "alert" | "incident") =>
  h.action === "created" && subject === "incident" ? "Incident opened" : ACTIONS[h.action] ?? words(h.action);
export const actorLabel = (h: HistoryEntry, name: (id: string) => string) =>
  h.actor === "device:help_button" ? "Help button" : h.officerId ? name(h.officerId)
    : h.actor.startsWith("system") ? "System" : name(h.actor);

export const CLOSED: readonly AlertStatus[] = ["resolved", "dismissed"];
export const isUuid = (v: string) => /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(v.trim());

export const callStatusLabel = (s: string) =>
  ({ queued: "Waiting", live: "In progress", transcribing: "Transcribing", analysing: "Analysing", complete: "Finished", partial: "Partly transcribed", failed: "Failed" })[s] ?? words(s);
export const decisionLabel = (k: string) => ({ confirmed: "Confirmed", unclear: "Unclear", false_alarm: "False alarm" })[k] ?? words(k);
export const minutes = (m: number, lang: Lang = "en") =>
  (m < 1 ? phrase(lang, "Under 1 min") : m < 90 ? phrase(lang, "{n} min", { n: Math.round(m) }) : phrase(lang, "{n} h", { n: (m / 60).toFixed(1) }));
