// The parts of the live connection that can be tested without a socket.
import type { Alert, LiveEvent, Line } from "@/lib/api/types";

/** Stored events carry a rising eventId. One already seen, or older, is a repeat. */
export class EventGate {
  private seen = new Set<number>();
  last: number | null = null;
  accept(event: LiveEvent): boolean {
    const id = event.eventId;
    if (event.type === "hello") {
      this.last = Math.max(this.last ?? 0, id ?? 0);
      return true;
    }
    if (id === undefined) return true; // interim text and pings have none
    if (this.seen.has(id)) return false;
    this.seen.add(id);
    if (this.seen.size > 2000) this.seen.delete(this.seen.values().next().value as number);
    this.last = Math.max(this.last ?? 0, id);
    return true;
  }
}

/** 1, 2, 4 … up to 30 seconds, spread out so that screens do not return together. */
export const retryDelay = (attempt: number, random = Math.random()) =>
  Math.min(30_000, 1000 * 2 ** Math.min(attempt, 5)) * (0.75 + random * 0.5);

export type Notice = Pick<Alert, "alertId" | "callId" | "category" | "severity" | "startMs" | "preview"> & { source: string };
const urgent = (s: string | undefined) => s === "critical" || s === "high";

/** The banners after one event: urgent alerts that nobody has taken up yet. */
export function noticesAfter(current: Notice[], e: LiveEvent): Notice[] {
  if (!e.type.startsWith("alert.") || !e.alertId) return current;
  const rest = current.filter((n) => n.alertId !== e.alertId);
  if (e.status !== "open" || !urgent(e.severity)) return rest;
  // Assigning an alert, or hiding its banner, must not bring the banner back.
  const before = current.find((n) => n.alertId === e.alertId);
  const known = before !== undefined;
  const fresh = e.type === "alert.created" || e.change === "severity_raised";
  if (!known && !fresh) return current;
  return [{ alertId: e.alertId, callId: e.callId ?? "", category: e.category!, severity: e.severity!, startMs: e.startMs ?? null, source: e.source ?? "ai", preview: before?.preview }, ...rest]
    .sort((a, b) => Number(b.severity === "critical") - Number(a.severity === "critical"));
}

/** Does this event bring words that a banner should show? Events carry none themselves. */
export const bringsWords = (e: LiveEvent) =>
  Boolean(e.alertId && e.detectionId) && e.status === "open" && urgent(e.severity)
  && (e.type === "alert.created" || (e.type === "alert.updated" && ["severity_raised", "evidence_added"].includes(e.change ?? "")));

/** Should this event make a sound? */
export const sounds = (e: LiveEvent) =>
  urgent(e.severity) && (e.type === "alert.created" || (e.type === "alert.updated" && e.change === "severity_raised"));

export interface Heard { side: string; text: string; interim: boolean }
/** The newest words of each call, by call and then by side. An event changes its own call only. */
export function heardAfter(all: Record<string, Heard[]>, e: LiveEvent): Record<string, Heard[]> {
  const interim = e.type === "transcript.partial";
  if ((!interim && e.type !== "transcript.final") || !e.callId || !e.text) return all;
  const side = e.channel ?? "";
  return { ...all, [e.callId]: [...(all[e.callId] ?? []).filter((h) => h.side !== side), { side, text: e.text, interim }] };
}

/** Add a saved line once, in order of time. */
export function addLine(lines: Line[], line: Line): Line[] {
  if (lines.some((l) => l.id === line.id)) return lines;
  return [...lines, line].sort((a, b) => a.startMs - b.startMs || a.index - b.index);
}
