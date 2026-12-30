"use client";
import { Printer, RefreshCw } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useEffect, useEffectEvent, useMemo, useRef, useState } from "react";
import { AlertTable } from "@/components/alert-table";
import { AudioPlayer, usePlayback } from "@/components/audio-player";
import { Busy, ErrorNote, Loading, Panel, SeverityTag, SourceTag } from "@/components/bits";
import { EvidenceTimeline } from "@/components/evidence-timeline";
import { FindingCard } from "@/components/finding-card";
import { AiText, BothLanguages, LanguageStatus, LanguageToggle, Title } from "@/components/language-bar";
import { TranscriptView } from "@/components/transcript";
import { VoicePanel } from "@/components/voice";
import { Button } from "@/components/ui/button";
import { alerts, recordings } from "@/lib/api/endpoints";
import type { CallReport } from "@/lib/api/types";
import { categoryShort, languageLabel, position } from "@/lib/format";
import type { Phrase } from "@/lib/i18n";
import { useLiveEvent } from "@/lib/live";
import { flagsOf } from "@/lib/marks";
import { useWords } from "@/lib/language";
import { CallTranslation } from "@/lib/report-language";
import { useAction, useLoad } from "@/lib/use-load";

/** A call with its audio, what the AI found in it, and its transcript. `finding` in the address opens one. */
export function CallView({ callId }: { callId: string }) {
  const { lang, t } = useWords();
  const wanted = useSearchParams().get("finding");
  const playback = usePlayback(callId);
  const report = useLoad(`report:${callId}`, (signal) => recordings.report(callId, signal));
  const own = useLoad(`call-alerts:${callId}`, (signal) => alerts.list({ callId, limit: 200 }, signal));
  const [picked, setPicked] = useState<string | null>(null);
  const opened = useRef(false);
  const page = useRef<HTMLDivElement>(null);
  const refresh = () => { report.reload(); own.reload(); };
  useLiveEvent((e) => { if (e.callId === callId && e.type.startsWith("alert.")) refresh(); });

  const r = report.data;
  const play = playback.playFrom;
  const show = (findingId: string) => {
    setPicked(findingId);
    const card = document.getElementById(`finding-${findingId}`), player = document.getElementById("player");
    // The player stays at the top on a wide screen, and its height depends on what was found.
    if (card && player) card.style.scrollMarginTop = `${(getComputedStyle(player).position === "sticky" ? player.offsetHeight + parseFloat(getComputedStyle(player).top) : 0) + 12}px`;
    card?.scrollIntoView({ block: "start", behavior: "smooth" });
  };
  const pick = (ms: number, findingId: string, endMs?: number) => { play?.(ms, endMs); show(findingId); };
  const toLine = (segmentId: string) => page.current?.querySelector(`[data-line="${segmentId}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  // From an alert: the finding is on screen and the sound is ready at its words, but silent.
  const arrive = useEffectEvent(() => {
    const f = r?.findings.find((x) => x.finding_id === wanted);
    if (!f || opened.current) return;
    opened.current = true;
    show(f.finding_id);
    playback.cue(f.evidence[0]!.start_time * 1000);
  });
  useEffect(() => { arrive(); }, [r, wanted]);

  const others = own.data?.alerts.filter((a) => !r?.findings.some((f) => f.alert_id === a.alertId)) ?? [];
  const flags = useMemo(() => flagsOf(r), [r]);
  const version = useMemo(() => (r ? JSON.stringify([r.conversation_summary, r.overall_risk_reason, r.uncertainty_notes, r.findings]) : null), [r]);
  return (
    <CallTranslation callId={callId} version={version}>
    <div ref={page} lang={lang} className="space-y-4">
      {report.error ? <ErrorNote error={report.error} retry={report.reload} /> : !r ? <Panel flush><Loading rows={3} label={t("Loading the report")} /></Panel> : <Overview report={r} onPick={show} changed={refresh} />}
      <Panel id="player" className="z-10 lg:top-22 print:hidden lg:[@media(min-height:44rem)]:sticky">
        <AudioPlayer callId={callId} playback={playback} flags={flags} track={r ? (now, length) => <EvidenceTimeline report={r} now={now} length={length} onPick={pick} /> : undefined} />
      </Panel>
      {r && r.findings.length > 0 && (
        <section aria-labelledby="findings" className="space-y-3">
          <h2 id="findings" className="text-lg font-semibold"><Title p="Evidence" /> <span className="font-normal text-muted-foreground">{t(r.findings.length === 1 ? "({n} finding, most severe first)" : "({n} findings, most severe first)", { n: r.findings.length })}</span></h2>
          {r.findings.map((f) => <FindingCard key={f.finding_id} finding={f} alert={own.data?.alerts.find((a) => a.alertId === f.alert_id) ?? null} picked={picked === f.finding_id} onPlay={play ? (ms, id, endMs) => { play(ms, endMs); setPicked(id); } : undefined} onLine={toLine} changed={refresh} />)}
        </section>
      )}
      {r?.voice && <VoicePanel voice={r.voice} length={(r.duration ?? 0) * 1000} onPlay={play} onLine={toLine} />}
      {others.length > 0 && <Panel title={t("Other alerts from this call")} flush><AlertTable alerts={others} compact /></Panel>}
      {r && <Reliance report={r} />}
      <TranscriptView callId={callId} report={r} onTime={play} onQuote={pick} onChanged={refresh} />
    </div>
    </CallTranslation>
  );
}

const STATE: Record<string, Phrase> = {
  not_analysed: "A private call is never analysed.", not_started: "The analysis has not started. It begins when the transcript is finished.",
  in_progress: "The analysis is running. This page updates by itself.",
};
function Overview({ report: r, onPick, changed }: { report: CallReport; onPick: (findingId: string) => void; changed: () => void }) {
  const again = useAction();
  const { lang, t, l } = useWords();
  const waiting = r.analysis === "in_progress" || r.analysis === "not_started";
  return (
    <Panel title={<Title p="Conversation intelligence report" />} note={t("Written by AI from a machine transcript. It can be wrong. It is not proof, and an officer decides.")}
      actions={<span className="flex flex-wrap gap-2 print:hidden">
        {r.can_analyse_again && <Button size="sm" variant={r.analysis === "incomplete" || r.outdated ? "default" : "outline"} disabled={again.busy} onClick={() => void again.run(async () => { await recordings.analyse(r.recording_id); changed(); })}>{again.busy ? <Busy /> : <RefreshCw />}{t("Analyse again")}</Button>}
        <Button size="sm" variant="outline" onClick={() => window.print()}><Printer />{t("Print")}</Button></span>}>
      {again.error && <ErrorNote className="mb-3" error={again.error} />}
      <div className="grid gap-x-8 gap-y-5 lg:grid-cols-[17rem_minmax(0,1fr)]">
        <div>
          <h3 className="text-sm font-semibold"><Title p="Overall risk, provisional" /></h3>
          <div className="mt-2 flex items-center gap-2 text-xl font-semibold [&>span]:text-base">{r.overall_risk ? <SeverityTag severity={r.overall_risk} /> : t(r.analysis === "done" ? "No open concern" : "Not assessed")}</div>
          <p className="mt-2 text-sm break-words"><AiText>{r.overall_risk_reason}</AiText></p>
          {r.requires_human_review && <p className="mt-2"><SourceTag kind="machine" /></p>}
        </div>
        <div>
          <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2"><h3 className="text-sm font-semibold"><Title p="What happened in the conversation" /></h3><LanguageToggle /></div>
          <LanguageStatus className="mt-2" />
          {r.conversation_summary ? <p className="mt-1 max-w-[75ch] break-words whitespace-pre-line"><AiText alone>{r.conversation_summary}</AiText></p>
            : <p className="mt-1 text-muted-foreground">{t(STATE[r.analysis] ?? (r.outdated ? "This call was analysed before summaries and translations existed. Analyse it again to get them." : "The analysis wrote no summary."))}</p>}
          <p className="mt-2 text-sm text-muted-foreground">{r.language.map((x) => languageLabel(x, lang)).join(", ") || t("Language not identified")}{r.duration ? `, ${t("{time} long", { time: position(r.duration * 1000) })}` : ""}{waiting && <> <Busy /></>}</p>
          <BothLanguages className="mt-2" />
        </div>
      </div>
      {r.threat_categories.length > 0 && (
        <div className="mt-5 border-t pt-4">
          <h3 className="text-sm font-semibold"><Title p="What was found" /></h3>
          <ul className="mt-2 flex flex-wrap gap-2">
            {r.threat_categories.map((c) => {
              const first = r.findings.find((f) => f.threat_category === c.category && f.verdict !== "officer_false_alarm");
              return <li key={c.category}><button type="button" className="flex max-w-full flex-wrap items-center gap-2 rounded-md border px-3 py-1.5 text-left hover:bg-accent" onClick={() => first && onPick(first.finding_id)}><SeverityTag severity={c.highest_severity} /><span className="font-medium">{l(categoryShort(c.category))}</span><span className="text-sm text-muted-foreground tabular-nums">{c.findings}</span></button></li>;
            })}
          </ul>
        </div>
      )}
    </Panel>
  );
}

/** What the reader cannot rely on, and what to do about it. */
function Reliance({ report: r }: { report: CallReport }) {
  const { t } = useWords();
  if (!r.uncertainty_notes.length && !r.recommended_review_actions.length) return null;
  const list = (items: string[]) => <ul className="mt-1 list-disc space-y-1 pl-5">{items.map((n) => <li key={n} className="break-words"><AiText>{n}</AiText></li>)}</ul>;
  return (
    <Panel title={<Title p="Limits and checks" />}>
      <div className="grid gap-5 md:grid-cols-2">
        <div><h3 className="text-sm font-semibold"><Title p="Limits of this transcript and analysis" /></h3>{r.uncertainty_notes.length ? list(r.uncertainty_notes) : <p className="mt-1">{t("None was noted. Machine transcripts can still mishear words, names and languages.")}</p>}</div>
        {r.recommended_review_actions.length > 0 && <div><h3 className="text-sm font-semibold"><Title p="Before anyone relies on it" /></h3>{list(r.recommended_review_actions)}</div>}
      </div>
    </Panel>
  );
}
