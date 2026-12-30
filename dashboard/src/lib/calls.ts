"use client";
import { useState } from "react";
import { detections } from "@/lib/api/endpoints";
import type { Finding, Quote } from "@/lib/api/types";
import { useLiveEvent, useRefreshOnReconnect } from "@/lib/live";
import { useOfficer } from "@/lib/session";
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

/** The findings of one call, with their quotes, by id. */
export function useFindings(callId: string) {
  const found = useLoad(`findings:${callId}`, async (signal) => {
    const { detections: rows } = await detections.list({ callId, limit: 50 }, signal);
    const full = await Promise.all(rows.map((d) => detections.get(d.detectionId, signal)));
    return new Map<string, Finding & { evidence: Quote[] }>(full.map((d) => [d.detectionId, d]));
  });
  useLiveEvent((e) => { if (e.callId === callId && e.type.startsWith("alert.")) found.reload(); });
  useRefreshOnReconnect(found.reload);
  return found;
}
