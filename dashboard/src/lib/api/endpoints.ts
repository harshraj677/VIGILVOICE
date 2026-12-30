import { ApiError, api, authHeaders, post, signedOut, toError, type Query } from "./client";
import type { Lang, ReportTranslation } from "@/lib/i18n";
import type * as T from "./types";

type Page<K extends string, V> = { [key in K]: V[] } & { nextCursor: string | null };
type S = AbortSignal | undefined;
const id = encodeURIComponent;
/** Asks a list of alerts for the translations that are kept. */
export const spoken = (lang: Lang): Query => (lang === "en" ? {} : { language: lang });

export const auth = {
  me: () => api<T.Officer>("/v1/auth/me", { quiet401: true }),
  login: (staffNo: string, password: string) =>
    api<{ officer: T.Officer; expiresAt: string; idleMinutes: number }>("/v1/auth/login",
      { method: "POST", body: { staffNo, password }, quiet401: true }),
  logout: () => api<void>("/v1/auth/logout", { method: "POST", body: {}, keepalive: true }),
};

export const alerts = {
  list: (query: Query, signal?: S) => api<Page<"alerts", T.Alert>>("/v1/alerts", { query, signal }),
  get: (a: string, signal?: S) => api<T.AlertDetail>(`/v1/alerts/${id(a)}`, { signal }),
  /** Recorded by the backend as this officer opening the evidence. */
  evidence: (a: string, context = 3) => api<T.Evidence>(`/v1/alerts/${id(a)}/evidence`, { query: { context } }),
  history: (a: string, signal?: S) => api<{ history: T.HistoryEntry[] }>(`/v1/alerts/${id(a)}/history`, { signal }),
  assignees: (signal?: S) => api<{ officers: T.Assignee[] }>("/v1/alerts/assignees", { signal }),
  processDetections: () => post<{ created: string[]; skipped: number }>("/v1/alerts/process-detections"),
  acknowledge: (a: string) => post<T.Alert>(`/v1/alerts/${id(a)}/acknowledge`),
  startReview: (a: string) => post<T.Alert>(`/v1/alerts/${id(a)}/start-review`),
  assign: (a: string, officerId: string, note?: string) => post<T.Alert>(`/v1/alerts/${id(a)}/assign`, { officerId, ...(note ? { note } : {}) }),
  note: (a: string, note: string) => post<T.Alert>(`/v1/alerts/${id(a)}/notes`, { note }),
  escalate: (a: string, reason: string) => post<T.Alert>(`/v1/alerts/${id(a)}/escalate`, { reason }),
  resolve: (a: string, assessment: "confirmed" | "unclear", reason: string) => post<T.Alert>(`/v1/alerts/${id(a)}/resolve`, { assessment, reason }),
  dismiss: (a: string, reason: string) => post<T.Alert>(`/v1/alerts/${id(a)}/dismiss`, { reason }),
};

export const incidents = {
  list: (query: Query, signal?: S) => api<Page<"incidents", T.Incident>>("/v1/incidents", { query, signal }),
  get: (i: string, signal?: S) => api<T.IncidentDetail>(`/v1/incidents/${id(i)}`, { signal }),
  history: (i: string, signal?: S) => api<{ history: T.HistoryEntry[] }>(`/v1/incidents/${id(i)}/history`, { signal }),
  create: (body: { title: string; description: string; alertIds: string[]; severity?: string; category?: string }) =>
    post<T.IncidentDetail>("/v1/incidents", body),
  update: (i: string, body: { title?: string; description?: string; severity?: string; category?: string }) =>
    post<T.IncidentDetail>(`/v1/incidents/${id(i)}/update`, body),
  link: (i: string, alertIds: string[]) => post<T.IncidentDetail>(`/v1/incidents/${id(i)}/alerts`, { alertIds }),
  assign: (i: string, officerId: string, note?: string) => post<T.IncidentDetail>(`/v1/incidents/${id(i)}/assign`, { officerId, ...(note ? { note } : {}) }),
  note: (i: string, note: string) => post<T.IncidentDetail>(`/v1/incidents/${id(i)}/notes`, { note }),
  move: (i: string, status: "in_progress" | "resolved" | "closed", reason?: string) =>
    post<T.IncidentDetail>(`/v1/incidents/${id(i)}/status`, { status, ...(reason ? { reason } : {}) }),
};

export const live = {
  list: (query: Query, signal?: S) => api<Page<"sessions", T.LiveSession>>("/v1/live-sessions", { query, signal }),
  get: (c: string, signal?: S) => api<T.LiveSessionDetail>(`/v1/live-sessions/${id(c)}`, { signal }),
  create: (body: { inmateId: string; contactId: string; authorityRef?: string }) => post<T.LiveSession>("/v1/live-sessions", body),
  notice: (c: string, side: T.Side) => post<T.LiveSession>(`/v1/live-sessions/${id(c)}/notice`, { side }),
  end: (c: string) => post<T.LiveSession>(`/v1/live-sessions/${id(c)}/end`),
  listen: (c: string) => post<{ token: string; url: string }>(`/v1/live-sessions/${id(c)}/tokens`, { role: "listener" }),
  health: (signal?: S) => api<T.LiveHealth>("/v1/live/health", { signal }),
  ticket: () => post<{ ticket: string; expiresInSeconds: number }>("/v1/live/ws-tickets"),
  /** Everything stored about the course of one call. It carries no words. */
  async events(c: string, signal?: S): Promise<T.LiveEvent[]> {
    const all: T.LiveEvent[] = [];
    for (;;) {
      const { events } = await api<{ events: T.LiveEvent[] }>(`/v1/live-sessions/${id(c)}/events`, { query: { after: all.at(-1)?.eventId ?? 0, limit: 500 }, signal });
      all.push(...events);
      if (events.length < 500) return all;
    }
  },
  version: (signal?: S) => api<T.Version>("/v1/version", { signal }),
  pipeline: (c: string, signal?: S) => api<T.Pipeline>(`/v1/live-sessions/${id(c)}/pipeline`, { signal }),
  /** Every saved line, in order. */
  async transcript(c: string, signal?: S): Promise<T.LiveTranscript> {
    const all: T.Line[] = [];
    let afterIndex = -1;
    for (;;) {
      const page = await api<T.LiveTranscript>(`/v1/live-sessions/${id(c)}/transcript`, { query: { afterIndex, limit: 500 }, signal });
      all.push(...page.segments);
      if (page.segments.length < 500) return { ...page, segments: all };
      afterIndex = page.nextAfterIndex;
    }
  },
};

export const recordings = {
  status: (c: string, signal?: S) => api<T.TranscriptStatus>(`/v1/recordings/${id(c)}/transcript/status`, { signal }),
  transcript: (c: string, signal?: S) => api<T.Transcript>(`/v1/recordings/${id(c)}/transcript`, { signal }),
  async lines(c: string, version: number, signal?: S): Promise<T.Line[]> {
    const all: T.Line[] = [];
    let cursor: string | null = null;
    do {
      const page: { segments: T.Line[]; nextCursor: string | null } =
        await api(`/v1/recordings/${id(c)}/transcript/segments`, { query: cursor === null ? { version, limit: 500 } : { cursor, limit: 500 }, signal });
      all.push(...page.segments);
      cursor = page.nextCursor;
    } while (cursor !== null);
    return all;
  },
  /** Everything found in the call. Recorded by the backend as this officer opening it. */
  report: (c: string, signal?: S) => api<T.CallReport>(`/v1/calls/${id(c)}/report`, { signal }),
  /** The report's words in another language. `content` false: only how far it is. */
  translation: (c: string, language: Lang, content: boolean, signal?: S) => api<ReportTranslation>(`/v1/calls/${id(c)}/report/translation`, { query: { language, content }, signal }),
  /** Translates only what has none. Nothing is analysed. */
  translate: (c: string, language: Lang) => post<ReportTranslation>(`/v1/calls/${id(c)}/report/translation?language=${language}`),
  analyse: (c: string) => post<{ analysis: string }>(`/v1/calls/${id(c)}/analyse`),
  analysis: (c: string, signal?: S) => api<T.Analysis>(`/v1/calls/${id(c)}/analysis`, { signal }),
  reprocess: (c: string) => post<{ callId: string; status: string }>(`/v1/recordings/${id(c)}/reprocess`),
  audioUrl: (c: string) => `/v1/recordings/${id(c)}/audio`,
  /** One byte, to learn why playback is unavailable before showing a player. */
  async checkAudio(c: string, signal?: S): Promise<void> {
    const r = await fetch(`/v1/recordings/${id(c)}/audio`, { headers: { ...authHeaders(), range: "bytes=0-0" }, signal, cache: "no-store" });
    if (r.ok) { await r.body?.cancel(); return; }
    if (r.status === 401) signedOut();
    throw toError(r.status, await r.json().catch(() => null));
  },
  /** The whole recording, to draw its waveform. */
  async sound(c: string, signal?: S): Promise<Response> {
    const r = await fetch(`/v1/recordings/${id(c)}/audio`, { headers: authHeaders(), signal, cache: "no-store" });
    if (r.ok) return r;
    if (r.status === 401) signedOut();
    throw toError(r.status, await r.json().catch(() => null));
  },
  /** XMLHttpRequest because fetch reports no upload progress. */
  upload(form: FormData, key: string, onProgress: (share: number) => void): Promise<{ callId: string; status: string }> {
    return new Promise((resolve, reject) => {
      const x = new XMLHttpRequest();
      x.open("POST", "/v1/recordings");
      for (const [k, v] of Object.entries(authHeaders())) x.setRequestHeader(k, v);
      x.setRequestHeader("Idempotency-Key", key);
      x.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(e.loaded / e.total); };
      x.onerror = () => reject(new ApiError(0, "The upload was interrupted. Send it again; it will not be stored twice.", "unreachable"));
      x.onload = () => {
        let body: unknown = null;
        try { body = JSON.parse(x.responseText); } catch { /* the status decides */ }
        if (x.status >= 200 && x.status < 300) return resolve(body as { callId: string; status: string });
        if (x.status === 401) signedOut();
        reject(toError(x.status, body));
      };
      x.send(form);
    });
  },
};

export const detections = {
  list: (query: Query, signal?: S) => api<Page<"detections", T.Finding>>("/v1/detections", { query, signal }),
  get: (d: string, signal?: S) => api<T.Finding & { evidence: T.Quote[] }>(`/v1/detections/${id(d)}`, { signal }),
};

const W = "/v1/code-words";
type WordBody = Pick<T.CodeWord, "phrase" | "aliases" | "meaning"> & { language: string; severity: string };
export const codeWords = {
  list: (signal?: S) => api<{ codeWords: T.CodeWord[]; canChange: boolean }>(W, { signal }),
  create: (body: WordBody) => post<T.CodeWord>(W, body),
  update: (w: string, body: Partial<WordBody> & { active?: boolean }) => post<T.CodeWord>(`${W}/${id(w)}/update`, body),
  history: (w: string, signal?: S) => api<{ history: T.CodeWordChange[] }>(`${W}/${id(w)}/history`, { signal }),
};

const D = "/v1/dashboard";
export const dashboard = {
  me: () => api<T.Officer>(`${D}/me`, { quiet401: true }),
  summary: (signal?: S) => api<T.Summary>(`${D}/summary`, { signal }),
  health: (signal?: S) => api<{ checkedAt: string; services: T.Service[] }>(`${D}/health`, { signal }),
  calls: (query: Query, signal?: S) => api<Page<"calls", T.StoredCall> & { languages: string[] }>(`${D}/calls`, { query, signal }),
  call: (c: string, signal?: S) => api<T.StoredCallDetail>(`${D}/calls/${id(c)}`, { signal }),
  search: (query: Query, signal?: S) => api<{ results: T.Hit[]; nextOffset: number | null }>(`${D}/search`, { query, signal }),
  report: (query: Query, signal?: S) => api<T.Report>(`${D}/reports`, { query, signal }),
  people: (q: string, signal?: S) => api<{ people: T.Person[]; more: boolean }>(`${D}/people`, { query: { q }, signal }),
  accounts: (signal?: S) => api<{ canChange: boolean; officers: T.Account[] }>(`${D}/officers`, { signal }),
  setActive: (o: string, active: boolean, reason: string) => post<{ active: boolean; openAlerts: number }>(`${D}/officers/${id(o)}/active`, { active, reason }),
  settings: (signal?: S) => api<T.ServiceSettings>(`${D}/settings`, { signal }),
  activity: (query: Query, signal?: S) => api<{ activity: T.Act[]; officers: { officerId: string; name: string }[]; nextOffset: number | null }>(`${D}/activity`, { query, signal }),
  audit: (query: Query, signal?: S) => api<{ entries: T.AuditEntry[]; nextBefore: number | null; newest: { seq: number; hash: string } | null }>(`${D}/audit`, { query, signal }),
  /** The backend records the export. `print` sends no file: the browser prints the page. */
  async export(body: { from: string; to: string; groupBy: T.GroupBy; kind: "alerts" | "summary" | "print" }): Promise<void> {
    const r = await fetch(`${D}/reports/export`, { method: "POST", headers: { ...authHeaders(), "content-type": "application/json" }, body: JSON.stringify(body), cache: "no-store" })
      .catch(() => { throw new ApiError(0, "Cannot reach the VIGILVOICE service. Check the connection.", "unreachable"); });
    if (r.status === 401) signedOut();
    if (!r.ok) throw toError(r.status, await r.json().catch(() => null));
    if (r.status === 204) return;
    const url = URL.createObjectURL(await r.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = `vigilvoice-${body.kind}-${body.from}-to-${body.to}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  },
};
