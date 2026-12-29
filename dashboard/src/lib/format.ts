import type { AlertStatus, HistoryEntry, LiveSession, Severity } from "@/lib/api/types";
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
export function monitoringView(s: Pick<LiveSession, "monitoring" | "missingAudio">, lang: Lang = "en"): MonitoringView {
  const view = (name: Phrase, detail: Phrase, tone: MonitoringView["tone"], values?: Values) => ({ label: phrase(lang, name), detail: phrase(lang, detail, values), tone });
  switch (s.monitoring) {
    case "monitored":
      return s.missingAudio.length
        ? view("Partly captured", "No audio is being captured from: {sides}.", "bad", { sides: s.missingAudio.map((x) => label(lang, sideLabel(x))).join(", ") })
        : view("Monitored", "Both sides are being captured.", "good");
    case "pending": return view("Not monitored yet", "Waiting for the notice or for capture to be confirmed.", "wait");
    case "private": return view("Private", "A privileged call. It is never captured, transcribed or listened to.", "quiet");
    case "ended": return view("Ended", "This call is over.", "quiet");
    case "failed": return view("Capture failed", "This call is not being monitored.", "bad");
    default: return view("Not monitored", "Nothing is capturing this call.", "bad");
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
