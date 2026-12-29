import type { AlertStatus, HistoryEntry, LiveSession, Severity } from "@/lib/api/types";
import { phrase, type Lang } from "@/lib/i18n";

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
/** When words were said: "0:03 to 0:05". Estimated times are marked. */
export function timeSpan(w: { startMs: number; endMs: number; timing: string }, lang: Lang = "en"): string {
  const [from, to] = [position(w.startMs), position(w.endMs)];
  return `${w.timing === "estimated" ? "≈ " : ""}${from === to ? from : phrase(lang, "{from} to {to}", { from, to })}`;
}
export const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;
export const shortId = (id: string) => id.slice(0, 8);

export const words = (value: string) => {
  const text = value.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
};
const LABELS: Record<string, string> = {
  threat: "Possible threat", abuse: "Possible abuse", coercion: "Possible coercion",
  planned_violence: "Possible planned violence", escape: "Possible escape planning",
  prohibited_activity: "Possible prohibited activity", distress: "Possible distress, check on wellbeing",
  help_request: "Help requested", other: "Other",
};
export const categoryLabel = (c: string) => LABELS[c] ?? words(c);
/** For charts and filters, where "possible" would repeat on every line. */
export const categoryShort = (c: string) =>
  ({ threat: "Threat", abuse: "Abuse", coercion: "Coercion", planned_violence: "Planned violence", escape: "Escape planning",
    prohibited_activity: "Prohibited activity", distress: "Distress", help_request: "Help request", other: "Other" })[c] ?? words(c);
export const severityLabel = (s: Severity) => words(s);
export const statusLabel = (s: string) =>
  ({ open: "New", dismissed: "Dismissed as false alarm" })[s] ?? words(s);
export const incidentStatusLabel = (s: string) => words(s);
export const assessmentLabel = (a: string) =>
  ({ confirmed: "Officer confirmed the concern", unclear: "Officer could not tell", false_alarm: "Officer dismissed as a false alarm" })[a] ?? words(a);
export const sideLabel = (channel: string | null | undefined) =>
  channel === "inmate" ? "Prisoner" : channel === "outside" ? "Outside party" : "Speaker not identified";
/** A side of a live call, or the label that the speech service gave a voice. */
export const speakerLabel = (id: string | null | undefined) => (id && id !== "inmate" && id !== "outside" && id !== "unknown" ? id : sideLabel(id));
export const languageLabel = (tag: string | null | undefined, lang: Lang = "en") => {
  if (!tag) return phrase(lang, "Language not identified");
  try { return new Intl.DisplayNames([lang], { type: "language" }).of(tag) ?? tag; } catch { return tag; }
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
    default: return { label: "Not monitored", detail: "Nothing is capturing this call.", tone: "bad" };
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
