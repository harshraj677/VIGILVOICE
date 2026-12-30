"use client";
import { useEffect } from "react";
import { ErrorNote, Facts, Loading, Panel, ToneTag } from "@/components/bits";
import { live } from "@/lib/api/endpoints";
import type { LiveSessionDetail, Pipeline } from "@/lib/api/types";
import { sideLabel, timeOfDay } from "@/lib/format";
import { useWords } from "@/lib/language";
import { partsView, seconds, stageView } from "@/lib/pipeline";
import { useLoad } from "@/lib/use-load";

/** Read every 3 seconds while the call is open. */
export function usePipeline(id: string, open: boolean) {
  const got = useLoad(`pipeline:${id}`, (signal) => live.pipeline(id, signal));
  const { reload } = got;
  useEffect(() => { reload(); if (!open) return; const t = setInterval(reload, 3000); return () => clearInterval(t); }, [open, reload]);
  return got;
}

export function CallStatus({ session, got }: { session: LiveSessionDetail; got: ReturnType<typeof usePipeline> }) {
  const { lang, t, l } = useWords();
  const at = (iso: string | null) => (iso ? timeOfDay(iso) : t("Never"));
  const p: Pipeline | null = got.data;
  if (!p) return <Panel title={t("Call status")}>{got.error ? got.error.status === 404 ? <p className="text-sm text-muted-foreground">{t("The running API is older than this screen and does not report this. It must be restarted.")}</p> : <ErrorNote error={got.error} retry={got.reload} /> : <Loading rows={3} />}</Panel>;
  const { lines, alerts } = p.delays;
  return (
    <Panel title={t("Call status")} note={`${got.error ? `${t("Could not be read again.")} ` : ""}${t("As of {time}", { time: timeOfDay(p.checkedAt) })}`}>
      <ul className="space-y-3">
        {p.sides.map((s) => {
          const view = stageView(s, lang);
          return (
            <li key={s.side} data-side={s.side} className="border-b pb-3">
              <div className="flex flex-wrap items-center justify-between gap-2"><span className="font-medium">{t("Audio of: {side}", { side: l(sideLabel(s.side)) })}</span><ToneTag view={view} /></div>
              <p className="mt-1 text-sm text-muted-foreground">{view.detail}</p>
              {session.monitored && <p className="mt-1 text-sm tabular-nums">{t("Received")}: {seconds(s.audioMs, lang)}.{s.untranscribedMs > 0 && <> {t("Not transcribed")}: <span className="text-high">{seconds(s.untranscribedMs, lang)}</span>.</>}{s.framesDiscarded > 0 && ` ${t("Packets left out")}: ${s.framesDiscarded}.`} {t("Last audio")}: {at(s.lastAudioAt)}.</p>}
            </li>
          );
        })}
        {partsView(p, lang).map(([name, view]) => (
          <li key={name}><div className="flex flex-wrap items-center justify-between gap-2"><span className="font-medium">{name}</span><ToneTag view={view} /></div>{view.detail && <p className="mt-0.5 text-sm text-muted-foreground">{view.detail}</p>}</li>))}
      </ul>
      <div className="mt-4 border-t pt-4"><Facts items={[
        [t("Last words"), at(p.lastTranscriptEventAt)],
        [t("Words shown after speech"), lines ? `${lines.estimated ? "≈ " : ""}${t("{time} (longest {max})", { time: seconds(lines.medianMs, lang), max: seconds(lines.maxMs, lang) })}` : t("Not measured yet")],
        [t("AI alert after the words"), alerts ? t("{time} (longest {max})", { time: seconds(alerts.medianMs, lang), max: seconds(alerts.maxMs, lang) }) : t("Not measured yet")],
        [t("Sound of the call"), t(session.monitored && p.recordsAudio ? "Recorded on the server" : "Not kept")],
      ]} /></div>
    </Panel>
  );
}
