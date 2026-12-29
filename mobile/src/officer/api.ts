// The backend's existing officer routes. Nothing here decides who may see what: the backend does.
import { ApiError, Http, need } from "@/api/http";

export const SEVERITIES = ["critical", "high", "medium", "low"] as const;
export type Severity = (typeof SEVERITIES)[number];
export type AlertStatus = "open" | "acknowledged" | "under_review" | "escalated" | "resolved" | "dismissed";
export interface Officer { id: string; staffNo: string; name: string | null; role: string }
export interface Alert {
  alertId: string; callId: string; source: "ai" | "help_button"; category: string; severity: Severity; status: AlertStatus;
  requiresHumanReview: boolean; createdAt: string; acknowledgedAt: string | null;
  closure: { assessment: "confirmed" | "unclear" | "false_alarm"; closedAt: string } | null;
}
export interface AlertDetail extends Alert { notice: string; incidentIds: string[]; finding: { explanation: string; innocentReading: string | null; transcriptIncomplete: boolean } | null }
export interface Incident { incidentId: string; title: string; category: string; severity: Severity; status: "open" | "in_progress" | "resolved" | "closed"; createdAt: string; updatedAt: string }
export interface Filters { severity: Severity[]; status: AlertStatus[]; cursor?: string }
export type Mode = "password" | "development";

export class OfficerApi {
  private staffNo: string | null = null; // development sign-in only, in memory only
  private signedOut: () => void = () => {};
  private http: Http;
  constructor(readonly base: string) {
    this.http = new Http(base, (): Record<string, string> => (this.staffNo ? { "x-dev-officer": this.staffNo } : {}));
  }
  whenSignedOut(f: () => void) { this.signedOut = f; }
  private async ask<T>(path: string, body?: unknown): Promise<T> {
    try {
      return await this.http.ask<T>(path, body === undefined ? { repeat: true } : { method: "POST", body });
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) this.signedOut();
      throw e;
    }
  }
  /** Which sign-in this backend has, and whether its cookie is still good. */
  async discover(): Promise<{ mode: Mode; officer: Officer | null }> {
    try {
      return { mode: "password", officer: await this.http.ask<Officer>("/v1/auth/me", { repeat: true }) };
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) return { mode: "password", officer: null };
      if (e instanceof ApiError && e.status === 404) return { mode: "development", officer: null };
      throw e;
    }
  }
  /** The password goes to the backend once. The session is an HttpOnly cookie that this code cannot read. */
  async signIn(mode: Mode, staffNo: string, password: string): Promise<Officer> {
    if (mode === "password")
      return need(await this.http.ask<{ officer: Officer }>("/v1/auth/login", { method: "POST", body: { staffNo, password } }), "officer").officer;
    this.staffNo = staffNo;
    try {
      return need(await this.http.ask<Officer>("/v1/dashboard/me"), "id", "role");
    } catch (e) {
      this.staffNo = null;
      throw e;
    }
  }
  async signOut(mode: Mode) {
    this.staffNo = null;
    if (mode === "password") await this.http.ask("/v1/auth/logout", { method: "POST", body: {} });
  }
  alerts({ severity, status, cursor }: Filters) {
    const q = [...severity.map((s) => `severity=${s}`), ...status.map((s) => `status=${s}`), "sort=urgent", "limit=30",
      ...(cursor ? [`cursor=${encodeURIComponent(cursor)}`] : [])];
    return this.ask<{ notice: string; alerts: Alert[]; nextCursor: string | null }>(`/v1/alerts?${q.join("&")}`);
  }
  alert(id: string) { return this.ask<AlertDetail>(`/v1/alerts/${id}`); }
  acknowledge(id: string) { return this.ask<Alert>(`/v1/alerts/${id}/acknowledge`, {}); }
  incidents() { return this.ask<{ incidents: Incident[] }>("/v1/incidents?limit=50"); }
  ticket() { return this.ask<{ ticket: string }>("/v1/live/ws-tickets", {}); }
}
