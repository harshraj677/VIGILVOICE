"use client";
import { ChevronRight, Siren, Square } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Ask } from "@/components/ask";
import { Between, Busy, ErrorNote, Loading, Panel, SeverityTag, SourceTag, StandInTag, StatusTag, TextLink, ToneTag } from "@/components/bits";
import { Button } from "@/components/ui/button";
import type { ApiError } from "@/lib/api/client";
import { alerts, live } from "@/lib/api/endpoints";
import type { Alert, Finding, LiveSession, Quote, Side } from "@/lib/api/types";
import { callLength, callView, categoryLabel, eventLabel, indicatorLabel, isStandIn, plural, position, shortId, sideLabel, timeOfDay, transcriptionView, type MonitoringView } from "@/lib/format";
import { useLive, useLiveEvent, useRefreshOnReconnect } from "@/lib/live";
import type { Heard } from "@/lib/live-core";
import { alertRules } from "@/lib/rules";
import { useOfficer } from "@/lib/session";
import { useAction, useLoad } from "@/lib/use-load";

export const over = (s: Pick<LiveSession, "status">) => s.status === "ended" || s.status === "ending";

/** The time, once a second while something on screen is counting. */
export function useNow(counting: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { if (!counting) return; const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, [counting]);
  return now;
}

/** The state of a call. An old answer must not keep saying "monitored" once the screen has lost touch. */
export function useCallView(stale: boolean) {
  const { connection, health } = useLive();
  return (s: LiveSession): MonitoringView => (!over(s) && s.monitoring === "monitored" && (stale || connection !== "online" || !health?.captureAvailable)
    ? { label: "Not confirmed", detail: "This screen has lost touch with the service, so it cannot say whether the call is being captured.", tone: "bad" } : callView(s));
}

const who = (s: LiveSession) => (s.inmate ? `${s.inmate.prisonerNo} ${s.inmate.name}` : "a prisoner who is not recorded");
export function EndCall({ session: s, onClose, onDone }: { session: LiveSession; onClose: () => void; onDone: () => void }) {
  return (
    <Ask title={`End call ${shortId(s.sessionId)}`} submit="End call" destructive onClose={onClose} fields={[]}
      description={`The call of ${who(s)} ends at once for both people. No other call is affected. This cannot be undone, and your name is recorded.`}
      onSubmit={async () => { try { await live.end(s.sessionId); } finally { onDone(); } }} />
  );
}

/** Whether one side is on the line, in words. */
const presence = (s: LiveSession, side: Side) => {
  const p = s.participants.find((x) => x.side === side);
  return p?.connected ? "on the line" : p?.joins ? "disconnected" : "not joined";
};

/** One card for each open call, with its own words, alerts and button. */
export function OpenCalls({ sessions, heard, error, onChanged }: { sessions: LiveSession[]; heard: Record<string, Heard[]>; error: ApiError | null; onChanged: () => void }) {
  const now = useNow(sessions.length > 0);
  const viewOf = useCallView(error !== null);
  const [ending, setEnding] = useState<LiveSession | null>(null);
  return (
    <>
      {ending && <EndCall session={ending} onClose={() => setEnding(null)} onDone={onChanged} />}
      <ul className="grid gap-4 p-4 lg:grid-cols-2">
        {sessions.map((s) => {
          const view = viewOf(s);
          const speech = transcriptionView(s);
          const said = heard[s.sessionId] ?? [];
          return (
            <li key={s.sessionId} data-call={s.sessionId} className="flex min-w-0 flex-col rounded-lg border bg-card">
              <div className="flex items-start justify-between gap-3 px-4 pt-3">
                <div className="min-w-0"><Between session={s} /></div>
                <div className="text-right"><ToneTag view={view} /><p className="mt-1 text-lg font-semibold tabular-nums" aria-label="Length of the call">{callLength(s, now)}</p></div>
              </div>
              <p className="px-4 text-sm text-muted-foreground">Call <span className="font-mono">{shortId(s.sessionId)}</span>, started {timeOfDay(s.createdAt)}. Prisoner {presence(s, "inmate")}, outside party {presence(s, "outside")}.</p>
              {view.tone === "bad" && <p className="px-4 pt-1 text-sm text-high">{view.detail}</p>}
              {s.monitored && (
                <div className="mx-4 mt-3 min-h-20 rounded-md bg-muted/60 px-3 py-2">
                  {said.length ? said.map((h) => (
                    <p key={h.side} className={h.interim ? "line-clamp-2 text-muted-foreground italic" : "line-clamp-2"}><span className="text-sm font-semibold not-italic">{sideLabel(h.side)}: </span>{h.text}{h.interim && "…"}</p>
                  )) : <p className="text-sm text-muted-foreground">New words appear here as they are spoken. Open the call for what was said before.</p>}
                </div>
              )}
              <p className="px-4 pt-2 text-sm text-muted-foreground">Transcription: {speech.state}{speech.by && `, ${speech.by}`} {speech.standIn && <span className="font-semibold">(test stand-in)</span>}</p>
              <div className="mt-auto flex flex-wrap items-center gap-2 px-4 py-3">
                <Button asChild size="sm"><Link href={`/live?id=${s.sessionId}`}>Open call<ChevronRight /></Link></Button>
                {!over(s) && <Button size="sm" variant="outline" onClick={() => setEnding(s)}><Square />End call</Button>}
                {s.alerts.total > 0 && <span className={s.alerts.pending ? "ml-auto flex items-center gap-1.5 text-sm font-semibold text-high" : "ml-auto text-sm text-muted-foreground"}>
                  {s.alerts.pending ? <><Siren className="size-4" aria-hidden />{plural(s.alerts.pending, "alert")} to review</> : `${plural(s.alerts.total, "alert")} reviewed`}</span>}
              </div>
            </li>
          );
        })}
      </ul>
    </>
  );
}

/** The alerts of one call with what was found and the words it rests on. */
export function CallAlerts({ list, findings, error, onChanged }: {
  list: Alert[]; findings: Map<string, Finding & { evidence: Quote[] }> | undefined; error: ApiError | null; onChanged: () => void;
}) {
  return (
    <Panel title="Alerts on this call" note="Prompts to look, not proof. Only an officer decides." flush>
      {error && <div className="p-4"><ErrorNote error={error} retry={onChanged} /></div>}
      <ul className="divide-y">{list.map((a) => <CallAlert key={a.alertId} a={a} f={a.detectionId ? findings?.get(a.detectionId) : undefined} onChanged={onChanged} />)}</ul>
    </Panel>
  );
}

function CallAlert({ a, f, onChanged }: { a: Alert; f: (Finding & { evidence: Quote[] }) | undefined; onChanged: () => void }) {
  const me = useOfficer();
  const { nameOf } = useLive();
  const act = useAction();
  const rule = alertRules(a, me).acknowledge;
  const take = () => void act.run(async () => { try { await alerts.acknowledge(a.alertId); } finally { onChanged(); } });
  return (
    <li data-alert={a.category} className="px-4 py-3">
      <div className="flex flex-wrap items-center gap-2"><SeverityTag severity={a.severity} /><StatusTag status={a.status} />{f?.foundBy === "dictionary" ? <SourceTag kind="dictionary" /> : a.source === "ai" && !a.closure && !isStandIn(f?.model.name) && <SourceTag kind="machine" />}<StandInTag model={f?.model.name} /><span className="ml-auto text-sm text-muted-foreground tabular-nums">at {position(a.startMs)}</span></div>
      <h3 className="mt-1.5 font-semibold">{categoryLabel(a.category)}</h3>
      {f && <>
        <p className="text-sm text-muted-foreground">{f.explanation}</p>
        {f.foundBy !== "dictionary" && <p className="mt-1 text-sm">AI certainty of the words: {f.certainty}</p>}
        {f.indicators && f.indicators.length > 0 && <ul aria-label="What was found together" className="mt-2 flex flex-wrap gap-1.5">{f.indicators.map((k) => <li key={k} className="rounded-md bg-muted px-2 py-0.5 text-sm">{indicatorLabel(k)}</li>)}</ul>}
        <ul aria-label="Words it rests on" className="mt-2 space-y-1">{f.evidence.map((q, i) => (
          <li key={i} className="border-l-4 border-gold bg-gold-soft px-3 py-1 text-sm"><span className="font-semibold">{sideLabel(q.channel)}, {position(q.startMs)}: </span><q lang={q.language ?? undefined}>{q.quote}</q></li>))}</ul>
      </>}
      {a.detectionId && !f && <p className="text-sm text-muted-foreground">Reading what it rests on…</p>}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {rule.show && <Button size="sm" disabled={act.busy || Boolean(rule.blocked)} title={rule.blocked ?? undefined} onClick={take}>{act.busy && <Busy />}Acknowledge</Button>}
        <Button asChild size="sm" variant="outline"><Link href={`/alerts?id=${a.alertId}`}>{a.closure ? "Open decision" : "Review evidence"}</Link></Button>
        <span className="text-sm text-muted-foreground">{a.closure ? `Decided by ${nameOf(a.closure.closedBy)}` : a.assignedTo ? `With ${nameOf(a.assignedTo)}` : "Nobody has it yet"}</span>
      </div>
      {act.error && <ErrorNote className="mt-2" error={act.error} />}
    </li>
  );
}

/** Joining, leaving, errors and the end of one call, newest first. */
export function CallLog({ id }: { id: string }) {
  const log = useLoad(`log:${id}`, (signal) => live.events(id, signal));
  useRefreshOnReconnect(log.reload);
  useLiveEvent((e) => { if (e.callId === id && (e.type.startsWith("session.") || e.type === "transcript.gap")) log.reload(); });
  const rows = (log.data ?? []).flatMap((e) => { const text = eventLabel(e); return text && e.at ? [{ id: e.eventId, at: e.at, text, bad: e.type === "session.error" || e.type === "transcript.gap" }] : []; }).reverse();
  return (
    <Panel title="What happened" flush>
      {log.error && <div className="p-4"><ErrorNote error={log.error} retry={log.reload} /></div>}
      {log.loading ? <Loading rows={2} /> : (
        <ol data-log className="max-h-72 space-y-1.5 overflow-y-auto px-4 py-3 text-sm" tabIndex={0} aria-label="What happened on this call">
          {rows.map((r) => <li key={r.id} className="grid grid-cols-[4.5rem_minmax(0,1fr)] gap-2"><time dateTime={r.at} className="text-muted-foreground tabular-nums">{timeOfDay(r.at)}</time><span className={r.bad ? "text-high" : ""}>{r.text}</span></li>)}
        </ol>
      )}
    </Panel>
  );
}

export const CallName = ({ session: s }: { session: LiveSession }) =>
  <><TextLink href={`/live?id=${s.sessionId}`}><Between session={s} /></TextLink><span className="text-sm text-muted-foreground">Call <span className="font-mono">{shortId(s.sessionId)}</span></span></>;
