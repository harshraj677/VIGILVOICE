"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Ask, type Field } from "@/components/ask";
import { AudioPlayer, usePlayback } from "@/components/audio-player";
import { Busy, ErrorNote, Facts, Loading, Panel, SeverityTag, SourceTag, StandInTag, StatusTag, TextLink, Timeline } from "@/components/bits";
import { NewIncident } from "@/components/new-incident";
import { LineTime } from "@/components/transcript";
import { Button } from "@/components/ui/button";
import { alerts } from "@/lib/api/endpoints";
import type { Alert, Evidence } from "@/lib/api/types";
import { assessmentLabel, categoryLabel, indicatorLabel, innocentView, languageLabel, position, shortId, sideLabel, when, words } from "@/lib/format";
import { useLive, useLiveEvent, useRefreshOnReconnect } from "@/lib/live";
import { alertRules, type Rule } from "@/lib/rules";
import { useOfficer } from "@/lib/session";
import { useAction, useLoad } from "@/lib/use-load";
import { cn } from "@/lib/utils";

type Open = "assign" | "note" | "escalate" | "resolve" | "dismiss" | "incident" | null;

export function AlertView({ alertId, onChanged }: { alertId: string; onChanged: () => void }) {
  const me = useOfficer();
  const { officers, nameOf } = useLive();
  const router = useRouter();
  const [open, setOpen] = useState<Open>(null);
  const [evidence, setEvidence] = useState<Evidence | null>(null);
  const [stale, setStale] = useState(false);
  const act = useAction();
  const reading = useAction();
  const alert = useLoad(`alert:${alertId}`, (signal) => alerts.get(alertId, signal));
  const history = useLoad(`history:${alertId}`, (signal) => alerts.history(alertId, signal));
  const playback = usePlayback(alert.data?.detectionId ? alert.data.callId : null);
  const refresh = () => { alert.reload(); history.reload(); };
  useRefreshOnReconnect(refresh);
  useLiveEvent((e) => {
    if (e.type.startsWith("alert.") && e.alertId === alertId) {
      refresh();
      if (e.change === "severity_raised") setStale(true); // new lines may have joined the evidence
    }
    if (e.type.startsWith("incident.")) alert.reload();
  });

  if (alert.loading) return <Panel flush><Loading rows={6} label="Loading alert" /></Panel>;
  if (!alert.data) return alert.error && <ErrorNote error={alert.error} retry={alert.reload} />;
  const a = alert.data;
  const f = a.finding;
  const listed = f?.foundBy === "dictionary";
  const rules = alertRules(a, me);
  const change = (action: () => Promise<Alert>) => async () => {
    try {
      await action();
    } finally {
      refresh(); // after a refusal too: someone else may have taken it
      onChanged();
    }
  };
  const now = (action: () => Promise<Alert>) => () => void act.run(change(action));
  const readEvidence = () => void reading.run(async () => { setEvidence(await alerts.evidence(alertId)); setStale(false); history.reload(); });
  const needsEvidence = Boolean(a.detectionId) && (!evidence || stale);
  const decideBlocked = rules.decide.blocked ?? (needsEvidence ? "Open the evidence before deciding." : null);

  const reason: Field = { name: "reason", label: "Reason", kind: "area", hint: "Kept in the alert's history. Describe the passage, not the person." };
  const dialogs = {
    assign: (
      <Ask title="Assign this alert" submit="Assign" onClose={() => setOpen(null)}
        description={me.role === "supervisor" ? "Give it to an officer of this prison. An escalated alert goes to a supervisor." : "Take an alert that nobody has. A supervisor can give it to someone else."}
        fields={[{ name: "officer", label: "Officer", kind: "select", options: officers.map((o) => [o.officerId, `${o.name} (${o.role})`] as const) }, { name: "note", label: "Note", kind: "area", optional: true }]}
        onSubmit={(v) => change(() => alerts.assign(alertId, v.officer!, v.note))()} />
    ),
    note: <Ask title="Add a remark" submit="Add remark" onClose={() => setOpen(null)} description="Remarks stay in the history and cannot be changed later." fields={[{ name: "note", label: "Remark", kind: "area" }]} onSubmit={(v) => change(() => alerts.note(alertId, v.note!))()} />,
    escalate: <Ask title="Escalate to a supervisor" submit="Escalate" onClose={() => setOpen(null)} description="A supervisor then decides. Nothing else happens by itself." fields={[reason]} onSubmit={(v) => change(() => alerts.escalate(alertId, v.reason!))()} />,
    resolve: (
      <Ask title="Record your decision" submit="Resolve alert" onClose={() => setOpen(null)} description="You judge this passage only. It is not a finding of guilt, and no action against anyone follows from it."
        fields={[{ name: "assessment", label: "What did you find?", kind: "select", options: [["confirmed", "The passage does need attention"], ["unclear", "I cannot tell from this evidence"]] }, reason]}
        onSubmit={(v) => change(() => alerts.resolve(alertId, v.assessment as "confirmed" | "unclear", v.reason!))()} />
    ),
    dismiss: <Ask title="Dismiss as a false alarm" submit="Dismiss alert" onClose={() => setOpen(null)} description="The passage does not need attention. The alert closes and stays in the records." fields={[reason]} onSubmit={(v) => change(() => alerts.dismiss(alertId, v.reason!))()} />,
    incident: <NewIncident alertIds={[alertId]} suggested={categoryLabel(a.category)} onClose={() => setOpen(null)} onCreated={(i) => router.push(`/incidents?id=${i}`)} />,
  };
  const blocked = [rules.acknowledge, rules.startReview, rules.escalate, rules.note, rules.assign].find((r) => r.show && r.blocked)?.blocked;
  const button = (rule: Rule, label: string, onClick: () => void, variant: "default" | "outline" = "outline") => rule.show && (
    <Button variant={variant} disabled={Boolean(rule.blocked) || act.busy} title={rule.blocked ?? undefined} onClick={onClick}>{label}</Button>
  );

  return (
    <div className="space-y-4">
      {open && dialogs[open]}
      <Panel>
        <div className="flex flex-wrap items-center gap-2"><SeverityTag severity={a.severity} /><StatusTag status={a.status} />{a.source === "ai" && !a.closure && <SourceTag kind={listed ? "dictionary" : "machine"} />}{a.closure && <SourceTag kind="officer" />}<StandInTag model={f?.model.name} /></div>
        <h2 className="mt-2 text-xl font-semibold">{categoryLabel(a.category)}</h2>
        <p className="mt-1 text-muted-foreground">
          {a.source === "help_button" ? <>Someone on a live call pressed the help button at {when(a.sourceAt)}. Check on the person.</>
            : <>From {position(a.startMs)} to {position(a.endMs)} in call <TextLink href={`/transcripts?id=${a.callId}`}>{shortId(a.callId)}</TextLink>. Raised {when(a.createdAt)}.</>}
        </p>
        {a.source === "help_button" && <p className="mt-2"><TextLink href={`/live?id=${a.callId}`}>Open the live call</TextLink></p>}
        <div className="mt-4 flex flex-wrap items-center gap-2 border-t pt-4">
          {act.busy && <Busy />}
          {button(rules.acknowledge, "Acknowledge and take it", now(() => alerts.acknowledge(alertId)), "default")}
          {button(rules.startReview, "Start review", now(() => alerts.startReview(alertId)), "default")}
          {button(rules.assign, "Assign", () => setOpen("assign"))}
          {button(rules.escalate, "Escalate", () => setOpen("escalate"))}
          {button(rules.note, "Add remark", () => setOpen("note"))}
          {button(rules.incident, "Open an incident", () => setOpen("incident"))}
          {a.closure && <p className="text-sm text-muted-foreground">This alert is closed.</p>}
        </div>
        {blocked && <p className="mt-2 text-sm text-muted-foreground">{blocked}</p>}
        {act.error && <ErrorNote className="mt-3" error={act.error} />}
      </Panel>

      {a.closure && (
        <Panel title="Officer decision" actions={<SourceTag kind="officer" />}>
          <p className="font-semibold">{assessmentLabel(a.closure.assessment)}</p>
          <p className="mt-1 max-w-[65ch] break-words whitespace-pre-wrap">{a.closure.reason}</p>
          <p className="mt-1 text-sm text-muted-foreground">{nameOf(a.closure.closedBy)}, {when(a.closure.closedAt)}</p>
        </Panel>
      )}

      {f && (
        <Panel title={listed ? "Which listed words were said" : "What the AI noticed"} actions={<SourceTag kind={listed ? "dictionary" : "machine"} />}>
          <div className="grid gap-5 md:grid-cols-2">
            <div><h3 className="text-sm font-semibold">Why it was flagged</h3><p className="mt-1">{f.explanation}</p></div>
            {f.interpretation && <div className="md:order-first"><h3 className="text-sm font-semibold">What the words mean in English</h3><p className="mt-1">{f.interpretation}</p></div>}
            <div><h3 className="text-sm font-semibold">How it could be innocent</h3><p className="mt-1">{innocentView(f)}</p></div>
          </div>
          {f.indicators && f.indicators.length > 0 && (
            <div className="mt-5"><h3 className="text-sm font-semibold">What was found together</h3>
              <ul className="mt-1 flex flex-wrap gap-2">{f.indicators.map((k) => <li key={k} className="rounded-md bg-muted px-2 py-1 text-sm">{indicatorLabel(k)}</li>)}</ul>
            </div>
          )}
          <div className="mt-4 border-t pt-4">
            <Facts items={[...(f.reviewPriority ? [["Review priority", words(f.reviewPriority)] as [string, string]] : []), ...(listed ? [] : [["AI certainty of the words", words(f.certainty)], ["Specific detail", words(f.specificity)], ["How soon", f.immediacy === "none" ? "No time given" : f.immediacy === "now" ? "Now" : "Within days"]] as [string, string][]), ["Heard from", f.channels.map(sideLabel).join(", ") || "Not identified"], ["Languages", f.spokenLanguage ? words(f.spokenLanguage).replace("_", " and ") : f.languages.map(languageLabel).join(", ") || "Not identified"], ["Found by", listed ? "The officers' list, not an AI" : f.model.name]]} />
          </div>
          {f.transcriptIncomplete && <p className="mt-3 rounded-md bg-gold-soft px-3 py-2 text-sm text-gold-ink">Part of this call was not transcribed, so words that change the meaning may be missing.</p>}
        </Panel>
      )}

      {a.detectionId && (
        <Panel title="Evidence" note="The exact words from the machine transcript, with the lines around them. Opening it is recorded." flush
          actions={evidence && <Button size="sm" variant="outline" disabled={reading.busy} onClick={readEvidence}>Read again</Button>}>
          {reading.error && <div className="p-4"><ErrorNote error={reading.error} retry={readEvidence} /></div>}
          {stale && evidence && <p role="status" className="bg-gold-soft px-4 py-2 text-sm text-gold-ink">This finding has grown since you opened it. Read the evidence again.</p>}
          {evidence ? (
            <ol className="py-2">
              {evidence.context.map((l) => (
                <li key={l.segmentId} className={cn("grid grid-cols-[4.5rem_minmax(0,1fr)] gap-x-3 px-4 py-2 sm:grid-cols-[4.5rem_8rem_minmax(0,1fr)]", l.quoted && "bg-gold-soft shadow-[inset_4px_0_0_var(--gold)]")}>
                  <LineTime ms={l.startMs} approximate={l.timing === "estimated"} onTime={playback.playFrom} />
                  <span className="text-sm font-semibold">{sideLabel(l.channel)}</span>
                  <p lang={l.language ?? undefined} className={cn("break-words max-sm:col-start-2", l.quoted && "font-medium")}>{l.text}{l.quoted && <span className="sr-only"> (quoted as evidence)</span>}</p>
                </li>
              ))}
              {evidence.context.some((l) => l.timing === "estimated") && <li className="px-4 pt-2 text-sm text-muted-foreground">≈ marks an estimated time.</li>}
            </ol>
          ) : <div className="p-4"><Button onClick={readEvidence} disabled={reading.busy}>{reading.busy && <Busy />}Open evidence</Button></div>}
          <div className="border-t p-4"><AudioPlayer callId={a.callId} playback={playback} /></div>
        </Panel>
      )}

      {rules.decide.show && (
        <Panel title="Your decision">
          <div className="flex flex-wrap gap-2">
            <Button disabled={Boolean(decideBlocked)} onClick={() => setOpen("resolve")}>Resolve</Button>
            <Button variant="outline" disabled={Boolean(decideBlocked)} onClick={() => setOpen("dismiss")}>Dismiss as false alarm</Button>
          </div>
          <p className="mt-2 text-sm text-muted-foreground">{decideBlocked ?? "You judge the passage, not the person. Your name and reason are kept."}</p>
        </Panel>
      )}

      {a.incidentIds.length > 0 && <Panel title="Incidents"><ul className="space-y-1">{a.incidentIds.map((i) => <li key={i}><TextLink href={`/incidents?id=${i}`}>Incident {shortId(i)}</TextLink></li>)}</ul></Panel>}
      <Panel title="History">
        {history.error ? <ErrorNote error={history.error} retry={history.reload} /> : history.data ? <Timeline entries={history.data.history} subject="alert" nameOf={nameOf} /> : <Loading rows={2} />}
      </Panel>
    </div>
  );
}
