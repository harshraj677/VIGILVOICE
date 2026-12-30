"use client";
import { Play } from "lucide-react";
import { useState } from "react";
import { AlertActions } from "@/components/alert-actions";
import { AudioPlayer, usePlayback } from "@/components/audio-player";
import { Busy, ErrorNote, Facts, Loading, Panel, SeverityTag, SourceTag, StandInTag, StatusTag, TextLink, Timeline } from "@/components/bits";
import { QuoteMeaning } from "@/components/finding-card";
import { AiText, LanguageBar } from "@/components/language-bar";
import { MarkedLine } from "@/components/marked-line";
import { LineTime } from "@/components/transcript";
import { Button } from "@/components/ui/button";
import { VoiceFit } from "@/components/voice";
import { alerts } from "@/lib/api/endpoints";
import type { Evidence } from "@/lib/api/types";
import { assessmentLabel, categoryLabel, indicatorLabel, innocentNote, languageLabel, position, shortId, sideLabel, timeSpan, when, words } from "@/lib/format";
import { useLive, useLiveEvent, useRefreshOnReconnect } from "@/lib/live";
import type { Mark } from "@/lib/marks";
import { alertRules } from "@/lib/rules";
import { useWords } from "@/lib/language";
import { CallTranslation } from "@/lib/report-language";
import { useOfficer } from "@/lib/session";
import { useAction, useLoad } from "@/lib/use-load";
import { cn } from "@/lib/utils";

const PRIORITY = { immediate: "At once", high: "High", standard: "Normal", routine: "Routine" } as const;
export function AlertView({ alertId, onChanged }: { alertId: string; onChanged: () => void }) {
  const me = useOfficer();
  const { lang, t, l } = useWords();
  const { nameOf } = useLive();
  const [evidence, setEvidence] = useState<Evidence | null>(null);
  const [stale, setStale] = useState(false);
  const reading = useAction();
  const alert = useLoad(`alert:${alertId}`, (signal) => alerts.get(alertId, signal));
  const history = useLoad(`history:${alertId}`, (signal) => alerts.history(alertId, signal));
  const playback = usePlayback(alert.data?.detectionId ? alert.data.callId : null);
  const refresh = () => { alert.reload(); history.reload(); };
  useRefreshOnReconnect(refresh);
  useLiveEvent((e) => {
    if (e.type.startsWith("alert.") && e.alertId === alertId) {
      refresh();
      if (e.change === "severity_raised" || e.change === "evidence_added") setStale(true); // new lines may have joined the evidence
    }
    if (e.type.startsWith("incident.")) alert.reload();
  });

  if (alert.loading) return <Panel flush><Loading rows={6} label={t("Loading alert")} /></Panel>;
  if (!alert.data) return alert.error && <ErrorNote error={alert.error} retry={alert.reload} />;
  const a = alert.data;
  const f = a.finding;
  const listed = f?.foundBy === "dictionary";
  const innocent = f && innocentNote(f);
  const rules = alertRules(a, me);
  const changed = () => { refresh(); onChanged(); };
  const readEvidence = () => void reading.run(async () => { setEvidence(await alerts.evidence(alertId)); setStale(false); history.reload(); });
  const evidenceRead = Boolean(evidence) && !stale;
  // The exact words, by line. The first of them is where Play begins.
  const marks = new Map<string, Mark[]>();
  for (const q of evidence?.evidence ?? []) {
    if (q.mark) marks.set(q.segmentId, [...(marks.get(q.segmentId) ?? []), { ...q.mark, severity: a.severity, findingId: a.detectionId!, category: a.category, ms: q.startMs, endMs: q.timing === "estimated" ? undefined : q.endMs }]);
  }
  // Until the evidence is open, only the time of the alert as a whole is known.
  const flags = a.closure?.assessment === "false_alarm" ? [] : evidence ? evidence.evidence.map((q) => ({ ms: q.startMs, endMs: q.endMs, severity: a.severity, category: a.category, quote: q.quote })) : a.startMs !== null && a.endMs !== null ? [{ ms: a.startMs, endMs: a.endMs, severity: a.severity, category: a.category }] : [];
  const translated = evidence?.evidence.filter((q) => q.translation) ?? [];

  return (
    <CallTranslation callId={a.callId} version={f ? JSON.stringify(f) : null} onReady={onChanged}>
    <div lang={lang} className="space-y-4">
      <LanguageBar />
      <Panel>
        <div className="flex flex-wrap items-center gap-2"><SeverityTag severity={a.severity} /><StatusTag status={a.status} />{a.source === "ai" && !a.closure && <SourceTag kind={listed ? "dictionary" : "machine"} />}{a.closure && <SourceTag kind="officer" />}<StandInTag model={f?.model.name} /></div>
        <h2 className="mt-2 text-xl font-semibold break-words">{l(categoryLabel(a.category))}</h2>
        <p className="mt-1 text-muted-foreground">
          {a.source === "help_button" ? t("Someone on a live call pressed the help button at {time}. Check on the person.", { time: when(a.sourceAt, lang) })
            : t("From {from} to {to} in call {call}. Raised {time}.", { from: position(a.startMs), to: position(a.endMs), call: shortId(a.callId), time: when(a.createdAt, lang) })}
        </p>
        {a.source === "ai" && <p className="mt-2"><TextLink href={`/transcripts?id=${a.callId}&finding=${a.detectionId}`}>{t("Open the full transcript at this evidence")}</TextLink></p>}
        {a.source === "help_button" && <p className="mt-2"><TextLink href={`/live?id=${a.callId}`}>{t("Open the live call")}</TextLink></p>}
        <div className="mt-4 border-t pt-4"><AlertActions alert={a} part="steps" evidenceRead={evidenceRead} changed={changed} /></div>
      </Panel>

      {a.closure && (
        <Panel title={t("Officer decision")} actions={<SourceTag kind="officer" />}>
          <p className="font-semibold">{l(assessmentLabel(a.closure.assessment))}</p>
          <p className="mt-1 max-w-[65ch] break-words whitespace-pre-wrap">{a.closure.reason}</p>
          <p className="mt-1 text-sm text-muted-foreground">{nameOf(a.closure.closedBy)}, {when(a.closure.closedAt, lang)}</p>
        </Panel>
      )}

      {f && (
        <Panel title={t(listed ? "Which listed words were said" : "What the AI noticed")} actions={<SourceTag kind={listed ? "dictionary" : "machine"} />}>
          <div className="grid gap-5 md:grid-cols-2">
            <div><h3 className="text-sm font-semibold">{t("Why it was flagged")}</h3><p className="mt-1 break-words"><AiText>{f.explanation}</AiText></p></div>
            {f.interpretation && <div className="md:order-first"><h3 className="text-sm font-semibold">{t("What the words mean, by the AI")}</h3><p className="mt-1 break-words"><AiText>{f.interpretation}</AiText></p></div>}
            <div><h3 className="text-sm font-semibold">{t("How it could be innocent")}</h3><p className="mt-1 break-words">{f.innocentReading && <AiText>{f.innocentReading}</AiText>}{f.innocentReading && innocent && " "}{innocent && t(innocent)}</p></div>
          </div>
          {f.indicators && f.indicators.length > 0 && (
            <div className="mt-5"><h3 className="text-sm font-semibold">{t("What was found together")}</h3>
              <ul className="mt-1 flex flex-wrap gap-2">{f.indicators.map((k) => <li key={k} className="rounded-md bg-muted px-2 py-1 text-sm">{l(indicatorLabel(k))}</li>)}</ul>
            </div>
          )}
          <div className="mt-4 border-t pt-4">
            <h3 className="text-sm font-semibold">{t("How serious it may be")}</h3>
            <p className="mt-1 mb-3 break-words"><AiText>{f.severityReason}</AiText></p>
            <Facts items={[...(f.reviewPriority ? [[t("Review priority"), l(PRIORITY[f.reviewPriority])]] as [string, string][] : []),
              ...(listed ? [] : [[t("AI certainty"), l(words(f.certainty))], [t("Said"), l(f.explicitness ? words(f.explicitness) : "Not assessed")], [t("Specific detail"), l(words(f.specificity))], [t("Time mentioned"), f.timeReference ?? t("None noted")], [t("Who or what is named"), f.target ?? t("None noted")], [t("How soon"), t(f.immediacy === "none" ? "No time given" : f.immediacy === "now" ? "Within a day" : "At a later time")]] as [string, string][]),
              [t("Heard from"), f.channels.map((c) => l(sideLabel(c))).join(", ") || t("Not identified")], [t("Languages"), f.languages.map((x) => languageLabel(x, lang)).join(", ") || t("Not identified")], [t("Found by"), listed ? t("The officers' list, not an AI") : f.model.name]]} />
          </div>
          {a.voice && <div className="mt-4 border-t pt-4"><h3 className="text-sm font-semibold">{t("How the voice sounded")}</h3><VoiceFit voice={a.voice} className="mt-1" /></div>}
          {f.uncertainty && <p className="mt-3 text-sm"><span className="font-semibold">{t("Uncertain:")}</span> <AiText>{f.uncertainty}</AiText></p>}
          {f.reviewSteps.length > 0 && <div className="mt-3 text-sm"><h3 className="font-semibold">{t("What to check")}</h3><ul className="mt-1 list-disc space-y-1 pl-5">{f.reviewSteps.map((x) => <li key={x} className="break-words"><AiText>{x}</AiText></li>)}</ul></div>}
          {f.transcriptIncomplete && <p className="mt-3 rounded-md bg-gold-soft px-3 py-2 text-sm text-gold-ink">{t("Part of this call was not transcribed, so words that change the meaning may be missing.")}</p>}
        </Panel>
      )}

      {a.detectionId && (
        <Panel title={t("Evidence")} note={t("The exact words from the machine transcript, with the lines around them. Opening it is recorded.")} flush
          actions={evidence && <span className="flex gap-2">{playback.playFrom && evidence.evidence[0] && <Button size="sm" onClick={() => { const q = evidence.evidence[0]!; playback.playFrom!(q.startMs, q.timing === "estimated" ? undefined : q.endMs); }}><Play />{t("Play evidence")}</Button>}<Button size="sm" variant="outline" disabled={reading.busy} onClick={readEvidence}>{t("Read again")}</Button></span>}>
          {reading.error && <div className="p-4"><ErrorNote error={reading.error} retry={readEvidence} /></div>}
          {stale && evidence && <p role="status" className="bg-gold-soft px-4 py-2 text-sm text-gold-ink">{t("This finding has grown since you opened it. Read the evidence again.")}</p>}
          {evidence ? (
            <ol className="py-2">
              {evidence.context.map((line) => (
                <li key={line.segmentId} className={cn("grid grid-cols-[4.5rem_minmax(0,1fr)] gap-x-3 px-4 py-2 sm:grid-cols-[4.5rem_8rem_minmax(0,1fr)]", line.quoted && "bg-gold-soft shadow-[inset_4px_0_0_var(--gold)]")}>
                  <LineTime ms={line.startMs} approximate={line.timing === "estimated"} onTime={playback.playFrom} />
                  <span className="text-sm font-semibold">{l(sideLabel(line.channel))}</span>
                  <p lang={line.language ?? undefined} className={cn("break-words max-sm:col-start-2", line.quoted && !marks.has(line.segmentId) && "font-medium")}><MarkedLine text={line.text} marks={marks.get(line.segmentId)} onPlay={playback.playFrom && ((ms, _, endMs) => playback.playFrom!(ms, endMs))} />{line.quoted && <span className="sr-only"> ({t("quoted as evidence")})</span>}</p>
                </li>
              ))}
              {evidence.context.some((line) => line.timing === "estimated") && <li className="px-4 pt-2 text-sm text-muted-foreground">{t("≈ marks an estimated time.")}</li>}
            </ol>
          ) : <div className="p-4"><Button onClick={readEvidence} disabled={reading.busy}>{reading.busy && <Busy />}{t("Open evidence")}</Button></div>}
          {lang === "en" ? translated.length > 0 && <div className="border-t p-4"><h3 className="text-sm font-semibold">{t("In English, by machine")}</h3><ul className="mt-1 space-y-1">{translated.map((q, i) => <li key={i}>{q.translation}{q.translationUnsure && <span className="text-sm text-muted-foreground"> ({t("uncertain")})</span>}</li>)}</ul></div>
            : evidence && <ul className="space-y-3 border-t p-4">{evidence.evidence.map((q, i) => <li key={i}><p className="text-sm text-muted-foreground">{timeSpan(q, lang)}. {t("Original words, {language}", { language: languageLabel(q.language, lang) })}</p><p className="font-semibold break-words" lang={q.language ?? undefined}><q>{q.quote}</q></p><QuoteMeaning quote={q.quote} language={q.language} english={q.translation} unsure={q.translationUnsure} segmentId={q.segmentId} mark={q.mark} /></li>)}</ul>}
          <div className="border-t p-4"><AudioPlayer callId={a.callId} playback={playback} flags={flags} /></div>
        </Panel>
      )}

      {rules.decide.show && (
        <Panel title={t("Your decision")}>
          <AlertActions alert={a} part="decision" evidenceRead={evidenceRead} changed={changed} />
        </Panel>
      )}

      {a.incidentIds.length > 0 && <Panel title={t("Incidents")}><ul className="space-y-1">{a.incidentIds.map((i) => <li key={i}><TextLink href={`/incidents?id=${i}`}>{t("Incident {id}", { id: shortId(i) })}</TextLink></li>)}</ul></Panel>}
      <Panel title={t("History")}>
        {history.error ? <ErrorNote error={history.error} retry={history.reload} /> : history.data ? <Timeline entries={history.data.history} subject="alert" nameOf={nameOf} /> : <Loading rows={2} />}
      </Panel>
    </div>
    </CallTranslation>
  );
}
