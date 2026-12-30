"use client";
import { useState } from "react";
import { detections } from "@/lib/api/endpoints";
import { isStandIn } from "@/lib/format";
import { useLiveEvent, useRefreshOnReconnect } from "@/lib/live";
import { useOfficer } from "@/lib/session";
import type { Finding, Quote, Severity } from "@/lib/api/types";
import { useLoad } from "@/lib/use-load";

export interface Upload { callId: string; name: string; at: string }
/** File names of this tab's uploads. The backend keeps the recording, not its file name. */
export function useUploads() {
  const key = `vigilvoice.uploads.${useOfficer().staffNo}`;
  const [uploads, setUploads] = useState<Upload[]>(() => {
    try { return JSON.parse(sessionStorage.getItem(key) ?? "[]"); } catch { return []; }
  });
  const add = (u: Upload) => setUploads((old) => {
    const next = [u, ...old.filter((x) => x.callId !== u.callId)].slice(0, 50);
    sessionStorage.setItem(key, JSON.stringify(next));
    return next;
  });
  return { uploads, add };
}

export interface Flag { category: string; severity: Severity; standIn: boolean; listed?: boolean }
/** The findings of one call by id, and which saved lines they quote, by segment id. */
export function useFindings(callId: string | null) {
  const found = useLoad(callId && `flags:${callId}`, async (signal) => {
    const { detections: rows } = await detections.list({ callId, limit: 50 }, signal);
    const full = await Promise.all(rows.map((d) => detections.get(d.detectionId, signal)));
    const flags = new Map<string, Flag>();
    const findings = new Map<string, Finding & { evidence: Quote[] }>(full.map((d) => [d.detectionId, d]));
    for (const d of full) for (const q of d.evidence) flags.set(q.segmentId, { category: d.category, severity: d.severity, standIn: isStandIn(d.model.name), listed: d.foundBy === "dictionary" });
    return { flags, findings };
  });
  useLiveEvent((e) => { if (e.callId === callId && e.type.startsWith("alert.")) found.reload(); });
  useRefreshOnReconnect(found.reload);
  return found;
}
