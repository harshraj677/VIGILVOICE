// What the backend answers. Its endpoints declare no response models, so
// /openapi.json has no shapes to generate from; these follow the code in
// backend/vigilvoice (upload, read_api, live_api, detection_api, alert_api, incident_api,
// dashboard_api).

export const SEVERITIES = ["critical", "high", "medium", "low", "info"] as const;
export type Severity = (typeof SEVERITIES)[number];
export const FINDING_CATEGORIES = [
  "threat", "abuse", "coercion", "planned_violence", "escape", "prohibited_activity", "distress", "code_word",
] as const;
export type AlertCategory = (typeof FINDING_CATEGORIES)[number] | "help_request";
export type IncidentCategory = AlertCategory | "other";
export const ALERT_STATUSES = ["open", "acknowledged", "under_review", "escalated", "resolved", "dismissed"] as const;
export type AlertStatus = (typeof ALERT_STATUSES)[number];
export const INCIDENT_STATUSES = ["open", "in_progress", "resolved", "closed"] as const;
export type IncidentStatus = (typeof INCIDENT_STATUSES)[number];
export type Side = "inmate" | "outside";
export type Role = "monitor" | "supervisor" | "auditor" | "admin";

export interface Officer { id: string | null; staffNo: string; name: string | null; role: Role | null; prisonId: string | null; expiresAt?: string | null; idleMinutes?: number | null }
export interface Assignee { officerId: string; name: string; role: Role }

export interface Alert {
  alertId: string; prisonId: string; callId: string; source: "ai" | "help_button";
  detectionId: string | null; category: AlertCategory; severity: Severity;
  startMs: number | null; endMs: number | null; sourceAt: string | null; status: AlertStatus;
  requiresHumanReview: boolean; assignedTo: string | null; assignedAt: string | null;
  acknowledgedAt: string | null; reviewStartedAt: string | null; escalatedAt: string | null;
  closure: { assessment: "confirmed" | "unclear" | "false_alarm"; reason: string; closedBy: string; closedAt: string } | null;
  createdAt: string; updatedAt: string;
}
export interface Finding {
  detectionId: string; callId: string; category: AlertCategory; severity: Severity;
  explanation: string; innocentReading: string | null; startMs: number | null; endMs: number | null;
  channels: string[]; languages: string[]; certainty: string; specificity: string; immediacy: string;
  transcriptIncomplete: boolean; timesSeen: number;
  /** Null when no words in the transcript support a harmless reading, or, in older findings, when none was given. */
  innocentReadingSupported?: boolean;
  interpretation?: string | null; indicators?: string[]; spokenLanguage?: string | null; scripts?: string[];
  foundBy?: "model" | "rules" | "dictionary"; reviewPriority?: "immediate" | "high" | "standard" | "routine";
  model: { provider: string; name: string; promptVersion: string };
  status: "pending_review" | "reviewed";
  review: { outcome: "concern" | "no_concern"; reviewedBy: string; reviewedAt: string | null; note: string | null } | null;
  createdAt: string;
}
export interface AlertDetail extends Alert { notice: string; finding: Finding | null; transcriptId: string | null; incidentIds: string[] }
export interface Quote {
  segmentId: string; quote: string; channel: string | null; startMs: number; endMs: number;
  language: string | null; timing: "provider" | "estimated";
}
export interface ContextLine {
  segmentId: string; index: number; channel: string | null; startMs: number; endMs: number;
  text: string; language: string | null; timing: "provider" | "estimated"; quoted: boolean;
}
export interface Mark { segmentId: string; quote: string }
export interface Evidence {
  notice: string; evidence: Quote[]; context: ContextLine[];
  indicatorEvidence?: { indicators: (Mark & { kind: string; source: "model" | "rules" })[]; innocentEvidence: Mark | null } | null;
}
export interface HistoryEntry {
  historyId: string; action: string; actor: string; officerId: string | null;
  fromStatus: string | null; toStatus: string | null; note: string | null;
  detail: Record<string, unknown> | null; at: string;
}

export interface Incident {
  incidentId: string; prisonId: string; title: string; description: string; category: IncidentCategory;
  severity: Severity; status: IncidentStatus; assignedTo: string; createdBy: string;
  closureReason: string | null; resolvedAt: string | null; closedAt: string | null;
  createdAt: string; updatedAt: string;
}
export interface IncidentDetail extends Incident { notice: string; alerts: Alert[]; callIds: string[] }

export type Monitoring = "private" | "failed" | "ended" | "monitored" | "pending" | "unmonitored";
export interface LiveSession {
  sessionId: string; callId: string; status: "waiting" | "ready" | "active" | "ending" | "ended";
  monitored: boolean; inmateId: string; createdAt: string; expiresAt: string;
  notice: { inmate: string | null; outside: string | null };
  captureStartedAt: string | null; endedAt: string | null; endReason: string | null;
  transcription: string | null; monitoring: Monitoring; failure: string | null;
  failedAt: string | null; missingAudio: string[];
  inmate: { prisonerNo: string; name: string } | null;
  contact: { relation: string; phoneEnding: string } | null;
  participants: { side: Side; connected: boolean; joins: number }[];
  /** The newest provider session of each side. */
  transcribedBy: { side: Side; provider: string; model: string; state: string; error: string | null }[];
  alerts: { total: number; pending: number };
}
export interface LiveSessionDetail extends LiveSession {
  recorded: boolean;
  tracks: { side: Side; startedMs: number; endedMs: number | null; audioMs: number; invalidFrames: number }[];
}
export interface Line {
  id: string; index: number; startMs: number; endMs: number; channel: string | null;
  speaker?: string | null; language: string | null; text: string; timing?: string;
}
export interface Gap { startMs: number; endMs: number | null; channel?: string | null; reason?: string | null }
export interface SideStatus {
  side: Side; stage: string; reason: string | null; session?: string | null; onBridge: boolean; lastBridgeAudioAt: string | null;
  framesReceived: number; audioMs: number; framesDiscarded: number; untranscribedMs: number; waitingMs: number;
  lastAudioAt: string | null; lastSoundAt: string | null; lastWordsAt: string | null;
}
export interface Delay { count: number; medianMs: number; maxMs: number }
/** What was last observed of each part of a live call. */
export interface Pipeline {
  callId: string; checkedAt: string; bridge: { state: string; exchange: boolean | null }; room: string; sides: SideStatus[];
  provider?: { name: string; model: string };
  lastTranscriptEventAt: string | null;
  detection: { state: string; waiting: number; failed: number; lastFinishedAt: string | null; reason: string | null };
  delays: { lines: (Delay & { estimated: boolean }) | null; alerts: Delay | null }; recordsAudio: boolean;
}
export interface CodeWord {
  codeWordId: string; phrase: string; aliases: string[]; language: string; meaning: string; severity: Severity;
  active: boolean; createdBy: string; createdAt: string; updatedBy: string; updatedAt: string;
}
export interface CodeWordChange { action: string; officerId: string; detail: Record<string, unknown>; at: string }
export interface LiveTranscript { status: string | null; segments: Line[]; gaps: Gap[]; nextAfterIndex: number }
export interface LiveHealth { captureAvailable: boolean; workers: number; /** Local stand-ins answer instead of a real AI. */ standIns?: boolean; lastHeartbeatAt: string | null }

export interface TranscriptStatus {
  callId: string; callStatus: string; currentVersion: number | null;
  failureReason: string | null; waitingReason: string | null;
  transcription: { status: string; version: number; errorCode: string | null; waitingToRetry: boolean } | null;
}
export interface Transcript {
  callId: string; transcriptId: string; version: number; status: string; provider: string;
  modelName: string; detectedLanguages: string[] | null; durationMs: number | null;
  segmentCount: number; gaps: Gap[] | null; completedAt: string | null;
}
export interface Analysis {
  callId: string; monitored: boolean; callStatus: string;
  analysis: "not_analysed" | "not_started" | "in_progress" | "incomplete" | "done";
  detections: { pendingReview: number; reviewed: number };
}

/** Noticed in an interim line: a word pattern or a listed code word. Never stored. */
export interface Provisional { kind: string; words: string }
/** Which code answers, and which services beside it run other code. */
export interface Version { contract: number; build: string; startedAt: string; services: Record<string, boolean>; outdated: string[] }

/** Anything from the event feed. Unknown types are ignored. */
export interface LiveEvent {
  type: string; eventId?: number; callId?: string; at?: string;
  alertId?: string; incidentId?: string; severity?: Severity; category?: AlertCategory;
  status?: string; assignedTo?: string | null; change?: string; source?: string;
  channel?: string; text?: string; language?: string | null; segmentId?: string | number;
  startMs?: number; endMs?: number; reason?: string; code?: string; timing?: string;
  provisional?: Provisional[];
  side?: Side; transcription?: string; missingAudio?: string[];
}

// /v1/dashboard
export type Tally = Record<string, number>;
export interface Recordings { received: number; analysed: number; failed: number; waiting: number }
export interface Act {
  id: string; about: "alert" | "incident"; aboutId: string; officerId: string; officerName: string; action: string;
  fromStatus: string | null; toStatus: string | null; note: string | null; hasNote: boolean; at: string;
}
export interface Summary {
  day: string; recordings: Recordings; live: { active: number; monitored: number; private: number };
  alerts: { pending: number; byStatus: Tally; today: number; todayBySeverity: Tally; todayByCategory: Tally };
  incidents: Tally; /** null for a role that sees totals only */ activity: Act[] | null;
}
export interface StoredCall {
  callId: string; source: "live" | "upload"; status: string; monitored: boolean; startedAt: string; endedAt: string | null;
  failure: string | null; failedAt: string | null; authorityRef: string | null; hasAudio: boolean;
  transcript: { status: string; version: number; languages: string[]; durationMs: number | null; gaps: number; completedAt: string | null } | null;
  durationMs: number | null; alerts: number; pendingAlerts: number;
}
export interface StoredCallDetail extends StoredCall { noticePlayedAt: string | null; timing: "provider" | "estimated" | null }
export interface Hit {
  callId: string; source: "live" | "upload"; startedAt: string; segmentId: string; startMs: number;
  timing: "provider" | "estimated"; channel: string | null; speaker: string | null; language: string | null; text: string;
}
export type GroupBy = "day" | "week" | "month";
interface Wait { medianMinutes: number | null; from: number }
export interface Report {
  from: string; to: string; groupBy: GroupBy; recordings: Recordings; liveCalls: { total: number; private: number; analysed: number };
  alerts: { total: number; pending: number; bySource: Tally; byCategory: Tally; bySeverity: Tally; byStatus: Tally; byDecision: Tally };
  incidents: { byStatus: Tally }; response: { acknowledge: Wait; decide: Wait };
  series: { start: string; alerts: number; analysed: number }[];
}
export interface Contact { contactId: string; relation: string; phoneEnding: string; privileged: boolean; verified: boolean }
export interface Person { inmateId: string; prisonerNo: string; name: string; contacts: Contact[] }
export interface Account { officerId: string; staffNo: string; name: string; role: Role; active: boolean }
export interface ServiceSettings {
  settings: Record<string, string | number | boolean | null>;
  authorities: { reference: string; calls: number; firstUsed: string; lastUsed: string }[];
  security?: SecurityControl[];
}
export interface SecurityControl { name: string; state: "on" | "off" | "warning" | "unknown"; detail: string }
export interface AuditEntry {
  seq: number; at: string; actor: string; actorName: string | null; staffNo: string | null;
  action: string; object: string; detail: Record<string, unknown>;
}
export interface Service { name: string; state: "running" | "degraded" | "offline" | "unknown"; detail: string; lastActivityAt: string | null }
