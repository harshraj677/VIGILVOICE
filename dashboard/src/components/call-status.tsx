"use client";
import { useEffect } from "react";
import { ErrorNote, Facts, Loading, Panel, ToneTag } from "@/components/bits";
import { live } from "@/lib/api/endpoints";
import type { LiveSessionDetail, Pipeline } from "@/lib/api/types";
import { sideLabel, timeOfDay } from "@/lib/format";
import { partsView, seconds, stageView } from "@/lib/pipeline";
import { useLoad } from "@/lib/use-load";

/** Read every 3 seconds while the call is open. */
export function usePipeline(id: string, open: boolean) {
  const got = useLoad(`pipeline:${id}`, (signal) => live.pipeline(id, signal));
  const { reload } = got;
  useEffect(() => { reload(); if (!open) return; const t = setInterval(reload, 3000); return () => clearInterval(t); }, [open, reload]);
  return got;
}

const at = (iso: string | null) => (iso ? timeOfDay(iso) : "Never");

export function CallStatus({ session, got }: { session: LiveSessionDetail; got: ReturnType<typeof usePipeline> }) {
  const p: Pipeline | null = got.data;
  if (!p) return <Panel title="Call status">{got.error ? got.error.status === 404 ? <p className="text-sm text-muted-foreground">The running API is older than this screen and does not report this. It must be restarted.</p> : <ErrorNote error={got.error} retry={got.reload} /> : <Loading rows={3} />}</Panel>;
  const { lines, alerts } = p.delays;
  return (
    <Panel title="Call status" note={got.error ? `Could not be read again. As of ${timeOfDay(p.checkedAt)}.` : `As of ${timeOfDay(p.checkedAt)}`}>
      <ul className="space-y-3">
        {p.sides.map((s) => {
          const view = stageView(s);
          return (
            <li key={s.side} data-side={s.side} className="border-b pb-3">
              <div className="flex flex-wrap items-center justify-between gap-2"><span className="font-medium">{sideLabel(s.side)} audio</span><ToneTag view={view} /></div>
              <p className="mt-1 text-sm text-muted-foreground">{view.detail}</p>
              {session.monitored && <p className="mt-1 text-sm tabular-nums">Received {seconds(s.audioMs)}{s.untranscribedMs > 0 && <>, not transcribed <span className="text-high">{seconds(s.untranscribedMs)}</span></>}{s.framesDiscarded > 0 && `, ${s.framesDiscarded} packets left out`}. Last audio: {at(s.lastAudioAt)}.</p>}
            </li>
          );
        })}
        {partsView(p).map(([name, view]) => (
          <li key={name}><div className="flex flex-wrap items-center justify-between gap-2"><span className="font-medium">{name}</span><ToneTag view={view} /></div>{view.detail && <p className="mt-0.5 text-sm text-muted-foreground">{view.detail}</p>}</li>))}
      </ul>
      <div className="mt-4 border-t pt-4"><Facts items={[
        ["Last words", at(p.lastTranscriptEventAt)],
        ["Words shown after speech", lines ? `${lines.estimated ? "≈ " : ""}${seconds(lines.medianMs)} (longest ${seconds(lines.maxMs)})` : "Not measured yet"],
        ["AI alert after the words", alerts ? `${seconds(alerts.medianMs)} (longest ${seconds(alerts.maxMs)})` : "Not measured yet"],
        ["Sound of the call", !session.monitored ? "Not kept" : p.recordsAudio ? "Recorded on the server" : "Not kept"],
      ]} /></div>
    </Panel>
  );
}
