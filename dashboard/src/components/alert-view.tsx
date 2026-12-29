"use client";
import { Play } from "lucide-react";
import { useState } from "react";
import { AlertActions } from "@/components/alert-actions";
import { AudioPlayer, usePlayback } from "@/components/audio-player";
import { Busy, ErrorNote, Facts, Loading, Panel, SeverityTag, SourceTag, StatusTag, TextLink, Timeline } from "@/components/bits";
import { MarkedLine } from "@/components/marked-line";
import { LineTime } from "@/components/transcript";
import { Button } from "@/components/ui/button";
import { alerts } from "@/lib/api/endpoints";
import type { Evidence } from "@/lib/api/types";
import { assessmentLabel, categoryLabel, languageLabel, position, shortId, sideLabel, when, words } from "@/lib/format";
import { useLive, useLiveEvent, useRefreshOnReconnect } from "@/lib/live";
import type { Mark } from "@/lib/marks";
import { alertRules } from "@/lib/rules";
import { useOfficer } from "@/lib/session";
import { useAction, useLoad } from "@/lib/use-load";
import { cn } from "@/lib/utils";

export function AlertView({ alertId, onChanged }: { alertId: string; onChanged: () => void }) {
  const me = useOfficer();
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

  if (alert.loading) return <Panel flush><Loading rows={6} label="Loading alert" /></Panel>;
  if (!alert.data) return alert.error && <ErrorNote error={alert.error} retry={alert.reload} />;
  const a = alert.data;
  const f = a.finding;
  const rules = alertRules(a, me);
  const changed = () => { refresh(); onChanged(); };
  const readEvidence = () => void reading.run(async () => { setEvidence(await alerts.evidence(alertId)); setStale(false); history.reload(); });
  const evidenceRead = Boolean(evidence) && !stale;
  // The exact words, by line. The first of them is where Play begins.
  const marks = new Map<string, Mark[]>();
  for (const q of evidence?.evidence ?? []) {
    if (q.mark) marks.set(q.segmentId, [...(marks.get(q.segmentId) ?? []), { ...q.mark, severity: a.severity, findingId: a.detectionId!, category: a.category, ms: q.startMs, endMs: q.timing === "estimated" ? undefined : q.endMs }]);
  }
  const translated = evidence?.evidence.filter((q) => q.translation) ?? [];

  return (
    <div className="space-y-4">
      <Panel>
        <div className="flex flex-wrap items-center gap-2"><SeverityTag severity={a.severity} /><StatusTag status={a.status} />{a.source === "ai" && !a.closure && <SourceTag kind="machine" />}{a.closure && <SourceTag kind="officer" />}</div>
        <h2 className="mt-2 text-xl font-semibold">{categoryLabel(a.category)}</h2>
        <p className="mt-1 text-muted-foreground">
          {a.source === "help_button" ? <>Someone on a live call pressed the help button at {when(a.sourceAt)}. Check on the person.</>
            : <>From {position(a.startMs)} to {position(a.endMs)} in call {shortId(a.callId)}. Raised {when(a.createdAt)}.</>}
        </p>
        {a.source === "ai" && <p className="mt-2"><TextLink href={`/transcripts?id=${a.callId}&finding=${a.detectionId}`}>Open the full transcript at this evidence</TextLink></p>}
        {a.source === "help_button" && <p className="mt-2"><TextLink href={`/live?id=${a.callId}`}>Open the live call</TextLink></p>}
        <div className="mt-4 border-t pt-4"><AlertActions alert={a} part="steps" evidenceRead={evidenceRead} changed={changed} /></div>
      </Panel>

      {a.closure && (
        <Panel title="Officer decision" actions={<SourceTag kind="officer" />}>
          <p className="font-semibold">{assessmentLabel(a.closure.assessment)}</p>
          <p className="mt-1 max-w-[65ch] break-words whitespace-pre-wrap">{a.closure.reason}</p>
          <p className="mt-1 text-sm text-muted-foreground">{nameOf(a.closure.closedBy)}, {when(a.closure.closedAt)}</p>
        </Panel>
      )}

      {f && (
        <Panel title="What the AI noticed" actions={<SourceTag kind="machine" />}>
          <div className="grid gap-5 md:grid-cols-2">
            <div><h3 className="text-sm font-semibold">Why it was flagged</h3><p className="mt-1">{f.explanation}</p></div>
            <div><h3 className="text-sm font-semibold">How it could be innocent</h3><p className="mt-1">{f.innocentReading ?? "The AI gave no innocent reading. Consider one yourself."}</p></div>
          </div>
          <div className="mt-4 border-t pt-4">
            <h3 className="text-sm font-semibold">How serious it may be</h3>
            <p className="mt-1 mb-3">{f.severityReason}</p>
            <Facts items={[["AI certainty", words(f.certainty)], ["Said", f.explicitness ? words(f.explicitness) : "Not assessed"], ["Specific detail", words(f.specificity)], ["Time mentioned", f.timeReference ?? "None noted"], ["Who or what is named", f.target ?? "None noted"], ["How soon", f.immediacy === "none" ? "No time given" : f.immediacy === "now" ? "Within a day" : "At a later time"], ["Heard from", f.channels.map(sideLabel).join(", ") || "Not identified"], ["Languages", f.languages.map(languageLabel).join(", ") || "Not identified"], ["Model", f.model.name]]} />
          </div>
          {f.uncertainty && <p className="mt-3 text-sm"><span className="font-semibold">Uncertain:</span> {f.uncertainty}</p>}
          {f.reviewSteps.length > 0 && <div className="mt-3 text-sm"><h3 className="font-semibold">What to check</h3><ul className="mt-1 list-disc space-y-1 pl-5">{f.reviewSteps.map((x) => <li key={x}>{x}</li>)}</ul></div>}
          {f.transcriptIncomplete && <p className="mt-3 rounded-md bg-gold-soft px-3 py-2 text-sm text-gold-ink">Part of this call was not transcribed, so words that change the meaning may be missing.</p>}
        </Panel>
      )}

      {a.detectionId && (
        <Panel title="Evidence" note="The exact words from the machine transcript, with the lines around them. Opening it is recorded." flush
          actions={evidence && <span className="flex gap-2">{playback.playFrom && evidence.evidence[0] && <Button size="sm" onClick={() => { const q = evidence.evidence[0]!; playback.playFrom!(q.startMs, q.timing === "estimated" ? undefined : q.endMs); }}><Play />Play evidence</Button>}<Button size="sm" variant="outline" disabled={reading.busy} onClick={readEvidence}>Read again</Button></span>}>
          {reading.error && <div className="p-4"><ErrorNote error={reading.error} retry={readEvidence} /></div>}
          {stale && evidence && <p role="status" className="bg-gold-soft px-4 py-2 text-sm text-gold-ink">This finding has grown since you opened it. Read the evidence again.</p>}
          {evidence ? (
            <ol className="py-2">
              {evidence.context.map((l) => (
                <li key={l.segmentId} className={cn("grid grid-cols-[4.5rem_minmax(0,1fr)] gap-x-3 px-4 py-2 sm:grid-cols-[4.5rem_8rem_minmax(0,1fr)]", l.quoted && "bg-gold-soft shadow-[inset_4px_0_0_var(--gold)]")}>
                  <LineTime ms={l.startMs} approximate={l.timing === "estimated"} onTime={playback.playFrom} />
                  <span className="text-sm font-semibold">{sideLabel(l.channel)}</span>
                  <p lang={l.language ?? undefined} className={cn("break-words max-sm:col-start-2", l.quoted && !marks.has(l.segmentId) && "font-medium")}><MarkedLine text={l.text} marks={marks.get(l.segmentId)} onPlay={playback.playFrom && ((ms, _, endMs) => playback.playFrom!(ms, endMs))} />{l.quoted && <span className="sr-only"> (quoted by the AI)</span>}</p>
                </li>
              ))}
              {evidence.context.some((l) => l.timing === "estimated") && <li className="px-4 pt-2 text-sm text-muted-foreground">≈ marks an estimated time.</li>}
            </ol>
          ) : <div className="p-4"><Button onClick={readEvidence} disabled={reading.busy}>{reading.busy && <Busy />}Open evidence</Button></div>}
          {translated.length > 0 && <div className="border-t p-4"><h3 className="text-sm font-semibold">In English, by machine</h3><ul className="mt-1 space-y-1">{translated.map((q, i) => <li key={i}>{q.translation}{q.translationUnsure && <span className="text-sm text-muted-foreground"> (uncertain)</span>}</li>)}</ul></div>}
          <div className="border-t p-4"><AudioPlayer callId={a.callId} playback={playback} /></div>
        </Panel>
      )}

      {rules.decide.show && (
        <Panel title="Your decision">
          <AlertActions alert={a} part="decision" evidenceRead={evidenceRead} changed={changed} />
        </Panel>
      )}

      {a.incidentIds.length > 0 && <Panel title="Incidents"><ul className="space-y-1">{a.incidentIds.map((i) => <li key={i}><TextLink href={`/incidents?id=${i}`}>Incident {shortId(i)}</TextLink></li>)}</ul></Panel>}
      <Panel title="History">
        {history.error ? <ErrorNote error={history.error} retry={history.reload} /> : history.data ? <Timeline entries={history.data.history} subject="alert" nameOf={nameOf} /> : <Loading rows={2} />}
      </Panel>
    </div>
  );
}
