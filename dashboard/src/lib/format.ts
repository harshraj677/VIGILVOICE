import type { AlertStatus, Finding, HistoryEntry, LiveEvent, LiveSession, Severity } from "@/lib/api/types";

const IST = "Asia/Kolkata";
const dateTime = new Intl.DateTimeFormat("en-IN", { timeZone: IST, day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
const clock = new Intl.DateTimeFormat("en-IN", { timeZone: IST, hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
const dayKey = new Intl.DateTimeFormat("en-CA", { timeZone: IST, year: "numeric", month: "2-digit", day: "2-digit" });

export const when = (iso: string | null | undefined) => (iso ? `${dateTime.format(new Date(iso))} IST` : "Not recorded");
export const timeOfDay = (iso: string) => clock.format(new Date(iso));
/** The calendar day in India, as YYYY-MM-DD. */
export const istDay = (at: string | Date) => dayKey.format(typeof at === "string" ? new Date(at) : at);
export const shortDay = (day: string) =>
  new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", day: "numeric", month: "short" }).format(new Date(`${day}T00:00:00Z`));

export function ago(iso: string, now = Date.now()): string {
  const s = Math.max(0, Math.round((now - Date.parse(iso)) / 1000));
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}
/** A position in a call: 0:07, 12:30, 1:02:03. */
export function position(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "–:––";
  const s = Math.floor(ms / 1000);
  const tail = `${String(s % 60).padStart(2, "0")}`;
  const m = Math.floor(s / 60);
  return m < 60 ? `${m}:${tail}` : `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}:${tail}`;
}
export const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;
export const shortId = (id: string) => id.slice(0, 8);

export const words = (value: string) => {
  const text = value.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
};
const WAITING: Record<string, string> = {
  transcription_off: "Transcription of recordings is switched off in the backend settings.",
  ffmpeg_missing: "The upload worker stopped: the audio converter (ffmpeg) was not found on the server.",
  service_refused: "The upload worker stopped: the speech service refused it. Its key, billing or model needs to be checked.",
  worker_not_running: "The upload worker is not running.",
};
/** What a queued recording waits for. Nothing is lost: it is taken up once the cause is fixed. */
export const waitingText = (reason: string | null) => (reason
  ? `${WAITING[reason] ?? `${words(reason)}.`} Tell an administrator. The recording is kept and is transcribed once this is fixed.`
  : "Waiting for its turn, or for the next try. This page keeps checking.");
const FAILED: Record<string, string> = {
  unreadable_audio: "the audio could not be read. Upload the file again",
  unsupported_format: "the file format is not supported",
  original_missing: "the stored file is missing",
  original_hash_mismatch: "the stored file is not the one that was uploaded",
  queue_unavailable: "it could not be queued",
  rejected_audio: "the speech service refused this audio",
  invalid_response: "the speech service gave an answer that could not be used",
  timeout: "the speech service did not answer in time",
  transient: "the speech service was not available, after several tries",
  rate_limited: "the speech service limited the requests, after several tries",
  attempts_spent: "all tries were used",
};
/** Why a transcription failed. The code of the run says more than the call's own. */
export function failureText(call: string | null, run: string | null | undefined): string {
  const code = call && call !== "transcription_failed" ? call : run;
  return code ? FAILED[code] ?? words(code).toLowerCase() : "no reason was recorded";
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
const INDICATORS: Record<string, string> = {
  targeted_person: "Aimed at a person", intent_to_harm: "Harm meant or hinted", weapon: "Weapon",
  planned_confrontation: "Planned confrontation", future_timing: "A time is given", intimidation: "Intimidation",
  condition: "A condition (\"if you do not...\")", repeated_intimidation: "Repeated intimidation",
};
export const indicatorLabel = (kind: string) => INDICATORS[kind] ?? words(kind);
/** What the officer reads under "How it could be innocent". A reading is shown as supported only if the transcript was quoted for it. */
export function innocentView(f: Pick<Finding, "innocentReading" | "innocentReadingSupported" | "foundBy">): string {
  if (f.foundBy === "dictionary") return f.innocentReading ?? "The words may have been meant in their usual sense.";
  if (f.innocentReading) return f.innocentReadingSupported ? f.innocentReading : `${f.innocentReading} (The AI quoted nothing from the call for this.)`;
  if (f.foundBy === "rules") return "Not assessed. Word patterns raised this, and the AI model did not. Read the lines around it.";
  return "The AI found no words in the transcript that support a harmless reading. Listen to the call and judge for yourself.";
}
export const languageLabel = (tag: string | null | undefined) => {
  if (!tag) return "Language not identified";
  try { return new Intl.DisplayNames(["en"], { type: "language" }).of(tag) ?? tag; } catch { return tag; }
};

export interface MonitoringView { label: string; detail: string; tone: "good" | "wait" | "bad" | "quiet" }
/** Only `monitored` may ever read as monitored. */
export function monitoringView(s: Pick<LiveSession, "monitoring" | "missingAudio">): MonitoringView {
  switch (s.monitoring) {
    case "monitored":
      return s.missingAudio.length
        ? { label: "Partly captured", detail: `No audio is being captured from: ${s.missingAudio.map(sideLabel).join(", ")}.`, tone: "bad" }
        : { label: "Monitored", detail: "Both sides are being captured.", tone: "good" };
    case "pending": return { label: "Not monitored yet", detail: "Waiting for the notice or for capture to be confirmed.", tone: "wait" };
    case "private": return { label: "Private", detail: "A privileged call. It is never captured, transcribed or listened to.", tone: "quiet" };
    case "ended": return { label: "Ended", detail: "This call is over.", tone: "quiet" };
    case "failed": return { label: "Capture failed", detail: "This call is not being monitored.", tone: "bad" };
    default: return { label: "Not monitored", detail: s.missingAudio.length ? `No audio arrives from: ${s.missingAudio.map(sideLabel).join(", ")}.` : "Nothing is capturing this call.", tone: "bad" };
  }
}

const REASONS: Record<string, string> = {
  ended_by_officer: "Ended by an officer", party_left: "One side hung up and did not come back", expired: "The time limit was reached",
  room_closed: "The call's room was closed", no_audio: "No audio arrived from one side", worker_lost: "The live worker stopped",
  worker_stopped: "The live worker was shut down", no_worker: "No live worker was running", capture_not_started: "Capture did not start in time",
  capture_start_failed: "Capture could not start", recording_failed: "The recording could not be written", abandoned: "The live worker gave the call up",
  recording_cut_short: "The recording is incomplete", capture_failed: "Capture failed",
};
export const reasonLabel = (code: string) => REASONS[code] ?? words(code);

/** The state of a call as a whole. Only `monitoringView` may say that it is monitored. */
export function callView(s: Pick<LiveSession, "status" | "monitored" | "monitoring" | "missingAudio" | "failure" | "endReason" | "captureStartedAt" | "participants">): MonitoringView {
  if (s.failure) return { label: "Failed", detail: `${s.status === "ended" ? "This call was ended because it could not be monitored" : "This call is being ended because it cannot be monitored"}. ${reasonLabel(s.failure)}.`, tone: "bad" };
  if (s.status === "ending") return { label: "Ending", detail: "The last lines are being saved.", tone: "wait" };
  if (s.status === "ended") {
    const why = s.endReason ? `${reasonLabel(s.endReason)}.` : "No reason was recorded.";
    return s.monitored && !s.captureStartedAt ? { label: "Ended, never monitored", detail: `${why} Nothing was captured.`, tone: "quiet" } : { label: "Completed", detail: why, tone: "quiet" };
  }
  const gone = s.participants.filter((p) => p.joins > 0 && !p.connected);
  if (gone.length && s.monitored) return { label: "Disconnected", detail: `${gone.map((p) => sideLabel(p.side)).join(" and ")} left. The call ends by itself unless they come back.`, tone: "bad" };
  return monitoringView(s);
}

/** 0:07, 12:30. From the call's creation to its end, or to now. */
export const callLength = (s: Pick<LiveSession, "createdAt" | "endedAt">, now: number) =>
  position(Math.max(0, (s.endedAt ? Date.parse(s.endedAt) : now) - Date.parse(s.createdAt)));

/** Demos and tests answer with local stand-ins, whose model names say so (backend providers.py). */
export const isStandIn = (model: string | null | undefined) => Boolean(model?.includes("stand-in"));
const PROVIDERS: Record<string, string> = { google: "Google Gemini", sarvam: "Sarvam AI" };
export const providerLabel = (p: string) => PROVIDERS[p] ?? words(p);
/** Who transcribes a call, and whether that works. */
export function transcriptionView(s: Pick<LiveSession, "monitored" | "transcription" | "transcribedBy" | "status">): { by: string; state: string; standIn: boolean; tone: MonitoringView["tone"] } {
  const by = [...new Set(s.transcribedBy.map((t) => providerLabel(t.provider)))].join(" and ");
  const standIn = s.transcribedBy.some((t) => isStandIn(t.model));
  const finished = s.status === "ending" || s.status === "ended";
  const [state, tone] = !s.monitored ? ["None: a private call", "quiet"] as const
    : finished ? [by ? "Finished" : "Not transcribed", "quiet"] as const
      : s.transcription === "ok" ? ["Working", "good"] as const
        : s.transcription === "degraded" ? ["Interrupted, trying again", "wait"] as const
          : s.transcription === "down" ? ["Not working: words are missing", "bad"] as const
            : s.transcribedBy.length ? ["Connecting", "wait"] as const : ["Not started", "quiet"] as const;
  return { by, state, standIn, tone };
}

/** One line of a call's log, or null for what is shown elsewhere. */
export function eventLabel(e: LiveEvent): string | null {
  switch (e.type) {
    case "session.started": return "Call created";
    case "session.participant_joined": return `${sideLabel(e.side)} connected`;
    case "session.participant_left": return `${sideLabel(e.side)} disconnected`;
    case "session.error": return `Error: ${reasonLabel(e.code ?? "unknown").toLowerCase()}`;
    case "session.ended": return `Call ended: ${reasonLabel(e.reason ?? "no reason recorded").toLowerCase()}`;
    case "transcript.gap": return `Not transcribed from ${position(e.startMs)}${e.channel ? `, ${sideLabel(e.channel).toLowerCase()}` : ""}${e.reason ? ` (${words(e.reason).toLowerCase()})` : ""}`;
    case "session.status_changed":
      if (e.transcription) return `Transcription: ${({ ok: "working", degraded: "interrupted", down: "not working" })[e.transcription] ?? e.transcription}`;
      if (e.missingAudio?.length) return `No audio from: ${e.missingAudio.map(sideLabel).join(", ")}`;
      return ({ ready: "Both sides heard the notice", active: e.missingAudio ? "Capture confirmed for both sides" : "Capture started", ending: "Ending" })[e.status ?? ""] ?? null;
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
export const minutes = (m: number) => (m < 1 ? "Under 1 min" : m < 90 ? `${Math.round(m)} min` : `${(m / 60).toFixed(1)} h`);
