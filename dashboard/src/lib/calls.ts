"use client";
import { useState } from "react";
import { useOfficer } from "@/lib/session";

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
