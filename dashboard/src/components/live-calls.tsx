"use client";
import { ChevronRight, Siren, Square } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Ask } from "@/components/ask";
import { Between, Busy, ErrorNote, Loading, Panel, SeverityTag, SourceTag, StandInTag, StatusTag, TextLink, ToneTag } from "@/components/bits";
import { QuoteWords, Why } from "@/components/finding-card";
import { Button } from "@/components/ui/button";
import type { ApiError } from "@/lib/api/client";
import { alerts, live } from "@/lib/api/endpoints";
import type { Alert, Finding, LiveSession, Side } from "@/lib/api/types";
import { callLength, callView, categoryLabel, eventLabel, indicatorLabel, isStandIn, position, shortId, sideLabel, timeOfDay, timeSpan, transcriptionView, words, type MonitoringView } from "@/lib/format";
import type { Phrase } from "@/lib/i18n";
import { useWords } from "@/lib/language";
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
  const { lang, t } = useWords();
  return (s: LiveSession): MonitoringView => (!over(s) && s.monitoring === "monitored" && (stale || connection !== "online" || !health?.captureAvailable)
    ? { label: t("Not confirmed"), detail: t("This screen has lost touch with the service, so it cannot say whether the call is being captured."), tone: "bad" } : callView(s, lang));
}

export function EndCall({ session: s, onClose, onDone }: { session: LiveSession; onClose: () => void; onDone: () => void }) {
  const { t } = useWords();
  return (
    <Ask title={t("End call {id}", { id: shortId(s.sessionId) })} submit={t("End call")} destructive onClose={onClose} fields={[]}
      description={`${s.inmate ? `${s.inmate.prisonerNo} ${s.inmate.name}` : t("Prisoner not recorded")}. ${t("The call ends at once for both people. No other call is affected. This cannot be undone, and your name is recorded.")}`}
      onSubmit={async () => { try { await live.end(s.sessionId); } finally { onDone(); } }} />
  );
}

/** Whether one side is on the line, in words. */
const presence = (s: LiveSession, side: Side): Phrase => {
  const p = s.participants.find((x) => x.side === side);
  return p?.connected ? "On the line" : p?.joins ? "Left the call" : "Not joined";
};

/** One card for each open call, with its own words, alerts and button. */
export function OpenCalls({ sessions, heard, error, onChanged }: { sessions: LiveSession[]; heard: Record<string, Heard[]>; error: ApiError | null; onChanged: () => void }) {
  const { lang, t, tn, l } = useWords();
  const now = useNow(sessions.length > 0);
  const viewOf = useCallView(error !== null);
  const [ending, setEnding] = useState<LiveSession | null>(null);
  return (
    <>
      {ending && <EndCall session={ending} onClose={() => setEnding(null)} onDone={onChanged} />}
      <ul className="grid gap-4 p-4 lg:grid-cols-2">
        {sessions.map((s) => {
          const view = viewOf(s);
          const speech = transcriptionView(s, lang);
          const said = heard[s.sessionId] ?? [];
          return (
            <li key={s.sessionId} data-call={s.sessionId} className="flex min-w-0 flex-col rounded-lg border bg-card">
              <div className="flex items-start justify-between gap-3 px-4 pt-3">
                <div className="min-w-0"><Between session={s} /></div>
                <div className="text-right"><ToneTag view={view} /><p className="mt-1 text-lg font-semibold tabular-nums" aria-label={t("Length of the call")}>{callLength(s, now)}</p></div>
              </div>
              <p className="px-4 text-sm text-muted-foreground">{t("Call {id}", { id: shortId(s.sessionId) })}, {t("from {time}", { time: timeOfDay(s.createdAt) })}. {(["inmate", "outside"] as const).map((side) => `${l(sideLabel(side))}: ${t(presence(s, side))}`).join(". ")}.</p>
              {view.tone === "bad" && <p className="px-4 pt-1 text-sm text-high">{view.detail}</p>}
              {s.monitored && (
                <div className="mx-4 mt-3 min-h-20 rounded-md bg-muted/60 px-3 py-2">
                  {said.length ? said.map((h) => (
                    <p key={h.side} className={h.interim ? "line-clamp-2 text-muted-foreground italic" : "line-clamp-2"}><span className="text-sm font-semibold not-italic">{l(sideLabel(h.side))}: </span>{h.text}{h.interim && "…"}</p>
                  )) : <p className="text-sm text-muted-foreground">{t("New words appear here as they are spoken. Open the call for what was said before.")}</p>}
                </div>
              )}
              <p className="px-4 pt-2 text-sm text-muted-foreground">{t("Transcription")}: {speech.state}{speech.by && `, ${speech.by}`} {speech.standIn && <span className="font-semibold">({t("test stand-in")})</span>}</p>
              <div className="mt-auto flex flex-wrap items-center gap-2 px-4 py-3">
                <Button asChild size="sm"><Link href={`/live?id=${s.sessionId}`}>{t("Open call")}<ChevronRight /></Link></Button>
                {!over(s) && <Button size="sm" variant="outline" onClick={() => setEnding(s)}><Square />{t("End call")}</Button>}
                {s.alerts.total > 0 && <span className={s.alerts.pending ? "ml-auto flex items-center gap-1.5 text-sm font-semibold text-high" : "ml-auto text-sm text-muted-foreground"}>
                  {s.alerts.pending ? <><Siren className="size-4" aria-hidden />{tn(s.alerts.pending, "{n} alert to review", "{n} alerts to review")}</> : tn(s.alerts.total, "{n} alert reviewed", "{n} alerts reviewed")}</span>}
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
  list: Alert[]; findings: Map<string, Finding> | undefined; error: ApiError | null; onChanged: () => void;
}) {
  const { t } = useWords();
  return (
    <Panel title={t("Alerts on this call")} note={t("Prompts to look, not proof. Only an officer decides.")} flush>
      {error && <div className="p-4"><ErrorNote error={error} retry={onChanged} /></div>}
      <ul className="divide-y">{list.map((a) => <CallAlert key={a.alertId} a={a} f={a.detectionId ? findings?.get(a.detectionId) : undefined} onChanged={onChanged} />)}</ul>
    </Panel>
  );
}

function CallAlert({ a, f, onChanged }: { a: Alert; f: Finding | undefined; onChanged: () => void }) {
  const me = useOfficer();
  const { lang, t, l } = useWords();
  const { nameOf } = useLive();
  const act = useAction();
  const rule = alertRules(a, me).acknowledge;
  const take = () => void act.run(async () => { try { await alerts.acknowledge(a.alertId); } finally { onChanged(); } });
  return (
    <li data-alert={a.category} className="px-4 py-3">
      <div className="flex flex-wrap items-center gap-2"><SeverityTag severity={a.severity} /><StatusTag status={a.status} />{f?.foundBy === "dictionary" ? <SourceTag kind="dictionary" /> : a.source === "ai" && !a.closure && !isStandIn(f?.model.name) && <SourceTag kind="machine" />}<StandInTag model={f?.model.name} /><span className="ml-auto text-sm text-muted-foreground tabular-nums">{t("at {time}", { time: position(a.startMs) })}</span></div>
      <h3 className="mt-1.5 font-semibold break-words">{l(categoryLabel(a.category))}</h3>
      {a.preview && <Why preview={a.preview} callId={a.callId} className="text-sm text-muted-foreground" />}
      {f && f.foundBy !== "dictionary" && <p className="mt-1 text-sm">{t("AI certainty")}: {l(words(f.certainty))}</p>}
      {f?.indicators && f.indicators.length > 0 && <ul aria-label={t("What was found together")} className="mt-2 flex flex-wrap gap-1.5">{f.indicators.map((k) => <li key={k} className="rounded-md bg-muted px-2 py-0.5 text-sm">{l(indicatorLabel(k))}</li>)}</ul>}
      {a.preview && <ul aria-label={t("Words it rests on")} className="mt-2 space-y-1">{a.preview.words.map((w, i) => (
        <li key={i} className="border-l-4 border-gold bg-gold-soft px-3 py-1 text-sm"><QuoteWords at={`${l(sideLabel(w.speaker))}, ${timeSpan(w, lang)}`} quote={w.quote} translation={w.translation} unsure={w.translationUnsure} language={w.language} localized={w.localized} /></li>))}</ul>}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {rule.show && <Button size="sm" disabled={act.busy || Boolean(rule.blocked)} title={rule.blocked ? l(rule.blocked) : undefined} onClick={take}>{act.busy && <Busy />}{t("Acknowledge")}</Button>}
        <Button asChild size="sm" variant="outline"><Link href={`/alerts?id=${a.alertId}`}>{t(a.closure ? "Open decision" : "Review evidence")}</Link></Button>
        <span className="text-sm text-muted-foreground">{a.closure ? t("Decided by {name}", { name: nameOf(a.closure.closedBy) }) : a.assignedTo ? t("With {name}", { name: nameOf(a.assignedTo) }) : t("Nobody yet")}</span>
      </div>
      {act.error && <ErrorNote className="mt-2" error={act.error} />}
    </li>
  );
}

/** Joining, leaving, errors and the end of one call, newest first. */
export function CallLog({ id }: { id: string }) {
  const { lang, t } = useWords();
  const log = useLoad(`log:${id}`, (signal) => live.events(id, signal));
  useRefreshOnReconnect(log.reload);
  useLiveEvent((e) => { if (e.callId === id && (e.type.startsWith("session.") || e.type === "transcript.gap")) log.reload(); });
  const rows = (log.data ?? []).flatMap((e) => { const text = eventLabel(e, lang); return text && e.at ? [{ id: e.eventId, at: e.at, text, bad: e.type === "session.error" || e.type === "transcript.gap" }] : []; }).reverse();
  return (
    <Panel title={t("What happened")} flush>
      {log.error && <div className="p-4"><ErrorNote error={log.error} retry={log.reload} /></div>}
      {log.loading ? <Loading rows={2} /> : (
        <ol data-log className="max-h-72 space-y-1.5 overflow-y-auto px-4 py-3 text-sm" tabIndex={0} aria-label={t("What happened on this call")}>
          {rows.map((r) => <li key={r.id} className="grid grid-cols-[4.5rem_minmax(0,1fr)] gap-2"><time dateTime={r.at} className="text-muted-foreground tabular-nums">{timeOfDay(r.at)}</time><span className={r.bad ? "text-high" : ""}>{r.text}</span></li>)}
        </ol>
      )}
    </Panel>
  );
}

export function CallName({ session: s }: { session: LiveSession }) {
  const { t } = useWords();
  return <><TextLink href={`/live?id=${s.sessionId}`}><Between session={s} /></TextLink><span className="text-sm text-muted-foreground">{t("Call {id}", { id: shortId(s.sessionId) })}</span></>;
}
