"use client";
import { ArrowLeft, Headphones, Plus, Square } from "lucide-react";
import type { Room } from "livekit-client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { Ask } from "@/components/ask";
import { Between, Busy, CallTag, Empty, ErrorNote, Facts, Loading, PageHeader, Panel, Select, StandInTag, ToneTag, Unavailable } from "@/components/bits";
import { CallAlerts, CallLog, CallName, EndCall, OpenCalls, over, useCallView, useNow } from "@/components/live-calls";
import { CallStatus, usePipeline } from "@/components/call-status";
import { Lines, MachineNote, useFollow } from "@/components/transcript";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ApiError } from "@/lib/api/client";
import { alerts, dashboard, live, recordings, spoken } from "@/lib/api/endpoints";
import type { Gap, Line, LiveSessionDetail, Pipeline, Provisional, Side } from "@/lib/api/types";
import { useFindings } from "@/lib/calls";
import { callLength, languageLabel, reasonLabel, shortId, sideLabel, timeOfDay, transcriptionView, when, words, type MonitoringView } from "@/lib/format";
import { useWords } from "@/lib/language";
import { useListWords } from "@/lib/list-words";
import { useLive, useLiveEvent, useRefreshOnReconnect } from "@/lib/live";
import { addLine, heardAfter, type Heard } from "@/lib/live-core";
import { marksOf, type Mark } from "@/lib/marks";
import { noticedLabel, silenceView, stageView } from "@/lib/pipeline";
import { useAction, useLoad, usePages } from "@/lib/use-load";

export default function LivePage() {
  const { t } = useWords();
  const id = useSearchParams().get("id");
  return <><title>{`${t("Live monitoring")} · VIGILVOICE`}</title>{id ? <Call key={id} id={id} /> : <Sessions />}</>;
}

function Sessions() {
  const { lang, t, tn } = useWords();
  const router = useRouter();
  const { health } = useLive();
  const [show, setShow] = useState("");
  const [starting, setStarting] = useState(false);
  const [heard, setHeard] = useState<Record<string, Heard[]>>({});
  const list = usePages("sessions", async (cursor, signal) => {
    const page = await live.list({ limit: 50, cursor }, signal);
    return { items: page.sessions, nextCursor: page.nextCursor };
  });
  const { reload } = list;
  useRefreshOnReconnect(reload);
  useLiveEvent((e) => {
    setHeard((h) => heardAfter(h, e));
    if (e.type.startsWith("session.") || e.type.startsWith("alert.")) reload();
  });
  // A silent worker sends no event, so the state is also read again now and then.
  useEffect(() => { const timer = setInterval(reload, 20_000); return () => clearInterval(timer); }, [reload]);
  const open = list.items?.filter((s) => s.status !== "ended") ?? [];
  const ended = list.items?.filter((s) => s.status === "ended") ?? [];
  const monitored = open.filter((s) => s.monitoring === "monitored").length;
  return (
    <>
      <PageHeader title={t("Live monitoring")} actions={<Button variant="brand" onClick={() => setStarting(true)}><Plus />{t("Start a call")}</Button>}>{t("Calls in progress and what is really being captured. A call counts as monitored only while capture is confirmed.")}</PageHeader>
      {starting && <StartCall onClose={() => setStarting(false)} onStarted={(id) => router.push(`/live?id=${id}`)} />}
      <div className="space-y-4">
        <Panel title={t("In progress")} flush note={list.items ? tn(open.length, "{n} call.", "{n} calls.") + ` ${t("Confirmed as monitored: {n}.", { n: monitored })}` : undefined}>
          {list.error && <div className="p-4"><ErrorNote error={list.error} retry={reload} /></div>}
          {list.loading ? <Loading /> : list.items && !open.length ? <Empty title={t("No call is in progress")}>{t(health?.captureAvailable === false ? "Capture is not running, so a monitored call cannot start." : "A call appears here as soon as it is created.")}</Empty>
            : <OpenCalls sessions={open} heard={heard} error={list.error} onChanged={reload} />}
        </Panel>
        {(ended.length > 0 || list.hasMore) && (
          <Panel title={t("Finished calls")} flush actions={<Select hideLabel label={t("Show")} value={show} onChange={setShow} options={[["", t("All")], ["failed", t("Failed only")]]} />}>
            <Table>
              <TableHeader><TableRow><TableHead className="pl-4">{t("Call")}</TableHead><TableHead>{t("Result")}</TableHead><TableHead>{t("Why it ended")}</TableHead><TableHead>{t("Alerts")}</TableHead><TableHead className="max-md:hidden">{t("Started")}</TableHead><TableHead className="pr-4 max-md:hidden">{t("Length")}</TableHead></TableRow></TableHeader>
              <TableBody>{ended.filter((s) => !show || s.failure).map((s) => (
                <TableRow key={s.sessionId} data-call={s.sessionId}>
                  <TableCell className="pl-4"><CallName session={s} /></TableCell><TableCell><CallTag session={s} /></TableCell>
                  <TableCell className="whitespace-normal">{s.failure ?? s.endReason ? reasonLabel((s.failure ?? s.endReason)!, lang) : t("Not recorded")}</TableCell>
                  <TableCell>{s.alerts.total ? s.alerts.pending ? t("{n} to review", { n: s.alerts.pending }) : t("{n} reviewed", { n: s.alerts.total }) : t("None")}</TableCell>
                  <TableCell className="max-md:hidden">{when(s.createdAt, lang)}</TableCell><TableCell className="pr-4 tabular-nums max-md:hidden">{callLength(s, 0)}</TableCell>
                </TableRow>))}</TableBody>
            </Table>
            {list.hasMore && <div className="border-t p-3 text-center"><Button variant="outline" onClick={list.more}>{t("Load older calls")}</Button></div>}
          </Panel>
        )}
      </div>
    </>
  );
}

function StartCall({ onClose, onStarted }: { onClose: () => void; onStarted: (id: string) => void }) {
  const { t, l } = useWords();
  const [q, setQ] = useState("");
  const people = useLoad(`people:${q}`, (signal) => dashboard.people(q, signal));
  const options = (people.data?.people ?? []).flatMap((p) => p.contacts.filter((c) => c.verified).map((c) =>
    [`${p.inmateId}|${c.contactId}`, t(c.privileged ? "{prisoner}, to {relation} (number ending {end}), private" : "{prisoner}, to {relation} (number ending {end})", { prisoner: `${p.prisonerNo} ${p.name}`, relation: l(words(c.relation)).toLowerCase(), end: c.phoneEnding })] as const));
  return (
    <Ask title={t("Start a call")} submit={t("Start call")} onClose={onClose}
      description={t("Only approved and verified contacts are listed. A privileged contact makes the call private: nothing is captured.")}
      fields={[{ name: "pair", label: t("Prisoner and contact"), kind: "select", options, hint: people.loading ? t("Reading the records…") : people.data?.more ? t("Only the first 50 prisoners are listed. Search to find others.") : options.length ? undefined : t("No verified contact matches.") },
        { name: "authorityRef", label: t("Authority for monitoring"), optional: true, max: 200, hint: t("Needed unless the contact is privileged.") }]}
      onSubmit={async (v) => {
        const [inmateId, contactId] = v.pair!.split("|") as [string, string];
        onStarted((await live.create({ inmateId, contactId, ...(v.authorityRef ? { authorityRef: v.authorityRef } : {}) })).sessionId);
      }}>
      <div><Label htmlFor="find-person" className="mb-1.5">{t("Search by prisoner number or name")}</Label><Input id="find-person" type="search" maxLength={100} value={q} onChange={(e) => setQ(e.target.value)} /></div>
      {people.error && <ErrorNote error={people.error} retry={people.reload} />}
    </Ask>
  );
}

function Call({ id }: { id: string }) {
  const { lang, t, l } = useWords();
  const session = useLoad(`session:${id}`, (signal) => live.get(id, signal));
  const act = useAction();
  const [ending, setEnding] = useState(false);
  const { reload } = session;
  useRefreshOnReconnect(reload);
  useLiveEvent((e) => { if (e.callId === id && e.type.startsWith("session.")) reload(); });
  const s = session.data;
  const viewOf = useCallView(session.error !== null);
  const now = useNow(Boolean(s && s.status !== "ended"));
  const finished = !s || s.status === "ended";
  useEffect(() => { if (finished) return; const timer = setInterval(reload, 15_000); return () => clearInterval(timer); }, [finished, reload]);
  const pipeline = usePipeline(id, !finished);
  const back = <Button asChild variant="ghost" size="sm" className="mb-2"><Link href="/live"><ArrowLeft />{t("All calls")}</Link></Button>;
  if (!s) return <>{back}{session.error ? <ErrorNote error={session.error} retry={reload} /> : <Panel flush><Loading rows={6} /></Panel>}</>;

  const view = viewOf(s);
  const speech = transcriptionView(s, lang);
  const act1 = (fn: () => Promise<unknown>) => () => void act.run(async () => { try { await fn(); } finally { reload(); } });
  const tone = { good: "border-good/40 bg-good-soft text-good", wait: "border-gold/50 bg-gold-soft text-gold-ink", bad: "border-high/40 bg-high-soft text-high", quiet: "bg-muted text-muted-foreground" }[view.tone];
  return (
    <>
      {back}
      {ending && <EndCall session={s} onClose={() => setEnding(false)} onDone={reload} />}
      <PageHeader title={t("Call {id}", { id: shortId(id) })} actions={!over(s) && <Button variant="destructive" onClick={() => setEnding(true)}><Square />{t("End call")}</Button>}>
        <Between session={s} />
      </PageHeader>
      <div className="space-y-4">
        <div role="status" className={`flex items-center justify-between gap-4 rounded-lg border px-4 py-3 ${tone}`}><div><p className="text-lg font-semibold">{view.label}</p><p>{view.detail}</p></div><p className="text-2xl font-semibold tabular-nums" aria-label={t("Length of the call")}>{callLength(s, now)}</p></div>
        {act.error && <ErrorNote error={act.error} />}
        <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_22rem]">
          <div className="min-w-0 space-y-4 xl:order-1">
            {!s.monitored ? <Unavailable title={t("Private call")}>{t("There is no transcript, no audio and no listening. The contact is privileged, or their entry on record leaves it unclear.")}</Unavailable> : <Captions id={id} session={s} pipeline={pipeline.data} />}
          </div>
          <div className="space-y-4 xl:order-2">
            {s.monitored && !over(s) && (
              <Panel title={t("Before capture starts")} note={t("Record that each side heard the monitoring notice.")}>
                <ul className="space-y-2">{(["inmate", "outside"] as Side[]).map((side) => (
                  <li key={side} className="flex items-center justify-between gap-2"><span>{l(sideLabel(side))}</span>
                    {s.notice[side] ? <span className="text-sm text-good">{t("Heard at {time}", { time: timeOfDay(s.notice[side]) })}</span> : <Button size="sm" variant="outline" disabled={act.busy} onClick={act1(() => live.notice(id, side))}>{t("Record notice")}</Button>}</li>))}</ul>
              </Panel>
            )}
            <CallStatus session={s} got={pipeline} />
            {s.monitored && !over(s) && <Listen id={id} session={s} />}
            <Panel title={t("Call details")}><Facts items={[[t("Call ID"), <span key="id" className="font-mono text-xs">{id}</span>], [t("Started"), when(s.createdAt, lang)], [t("Capture started"), s.captureStartedAt ? when(s.captureStartedAt, lang) : t("Not started")], [t("Transcription"), speech.state], [t("Transcribed by"), s.transcribedBy.length ? s.transcribedBy.map((x) => <span key={x.side} className="block">{l(sideLabel(x.side))}: {x.model}{x.state === "failed" && !over(s) ? ` (${t("session lost")})` : ""}</span>) : t("Nobody yet")],
              ...s.participants.map((p) => [l(sideLabel(p.side)), t(p.connected ? over(s) ? "On the line until the end" : "Connected" : p.joins ? "Left the call" : "Not joined")] as [string, string]), ...(s.endedAt ? [[t("Ended"), when(s.endedAt, lang)], [t("End reason"), s.endReason ? reasonLabel(s.endReason, lang) : t("Not recorded")]] as [string, string][] : [])]} /></Panel>
            <CallLog id={id} />
          </div>
        </div>
      </div>
    </>
  );
}

const SIDES: Side[] = ["inmate", "outside"];
type Interim = [string, { text: string; startMs: number; language: string | null; provisional: Provisional[] }];
/** One side's own panel, or the whole conversation when it has no title. */
function SideWords({ title, state, lines, gaps, marks, start, interim }: {
  title: string | null; state: Pick<MonitoringView, "label" | "detail" | "tone"> | null; lines: Line[]; gaps: Gap[]; marks: Map<string, Mark[]>; start: string | null; interim: Interim[];
}) {
  const { lang, t, l } = useWords();
  const { box, follow, onScroll, jump } = useFollow(`${lines.length}:${interim.map(([, p]) => p.text.length).join()}`);
  return (
    <section aria-label={title ?? t("Conversation")} className="relative min-w-0">
      {title && <div className="flex flex-wrap items-center justify-between gap-2 border-b bg-muted/50 px-4 py-2"><h3 className="font-semibold">{title}</h3>{state && <ToneTag view={state} />}{state && (state.tone === "bad" || state.tone === "wait") && <p className="w-full text-sm text-muted-foreground">{state.detail}</p>}</div>}
      <div ref={box} onScroll={onScroll} tabIndex={0} role="region" aria-label={title ? t("Words of: {side}", { side: title }) : t("All words")} className="h-[28rem] overflow-y-auto py-2">
        {!lines.length && !gaps.length && !interim.length && <p className="px-4 py-6 text-sm text-muted-foreground">{t("No words from this side.")}</p>}
        <Lines lines={lines} gaps={gaps} marks={marks} approximate start={start} narrow={Boolean(title)} />
        {interim.map(([side, p]) => <p key={side} className={`grid grid-cols-[4.5rem_minmax(0,1fr)] gap-x-3 px-4 py-2 text-muted-foreground italic ${title ? "" : "sm:grid-cols-[4.5rem_8rem_minmax(0,1fr)]"}`}><span className="text-xs font-semibold not-italic">{t("Interim")}</span>{!title && <span className="text-sm font-semibold not-italic">{l(sideLabel(side))}</span>}<span lang={p.language ?? undefined} className="max-sm:col-start-2">{p.text}…{p.language && <span className="block text-xs not-italic">{languageLabel(p.language, lang)}</span>}
          {p.provisional.map((n) => <span key={`${n.kind}:${n.words}`} data-provisional={n.kind} className="mt-1 block rounded-md bg-gold-soft px-2 py-0.5 text-sm text-gold-ink not-italic">{t("Provisional: {kind}, “{words}”. Waiting for the final words.", { kind: l(noticedLabel(n.kind)), words: n.words })}</span>)}</span></p>)}
      </div>
      {!follow && <Button size="sm" className="absolute right-5 bottom-3 shadow" onClick={jump}>{t("Jump to latest")}</Button>}
    </section>
  );
}

function Captions({ id, session, pipeline }: { id: string; session: LiveSessionDetail; pipeline: Pipeline | null }) {
  const { lang, t, l } = useWords();
  const saved = useLoad(`live-text:${id}`, (signal) => live.transcript(id, signal));
  const [fresh, setFresh] = useState<Line[]>([]);
  const [mixed, setMixed] = useState(false);
  const [gaps, setGaps] = useState<Gap[]>([]);
  const [partial, setPartial] = useState<Record<string, Interim[1]>>({});
  const timers = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
  const findings = useFindings(id);
  const speech = transcriptionView(session, lang);
  const raised = useLoad(`live-alerts:${id}:${lang}`, (signal) => alerts.list({ callId: id, limit: 50, sort: "urgent", quotes: "true", ...spoken(lang) }, signal));
  useListWords(raised.data?.alerts, raised.reload);
  const report = useLoad(`live-report:${id}`, (signal) => recordings.report(id, signal)); // where the exact words stand
  const marks = useMemo(() => marksOf(report.data), [report.data]);
  useRefreshOnReconnect(() => { saved.reload(); raised.reload(); report.reload(); });
  useEffect(() => { const all = timers.current; return () => Object.values(all).forEach(clearTimeout); }, []);
  useLiveEvent((e) => {
    if (e.callId !== id) return;
    const side = e.channel ?? "";
    const clear = () => setPartial((p) => { const next = { ...p }; delete next[side]; return next; });
    if (e.type === "transcript.partial" && e.text) {
      const text = e.text;
      setPartial((p) => ({ ...p, [side]: { text, startMs: e.startMs ?? 0, language: e.language ?? null, provisional: e.provisional ?? [] } }));
      clearTimeout(timers.current[side]);
      timers.current[side] = setTimeout(clear, 10_000); // no longer current
    }
    if (e.type === "transcript.final") {
      clear();
      if (e.text === undefined || e.segmentId === undefined) saved.reload();
      else setFresh((l) => addLine(l, { id: String(e.segmentId), index: Number.MAX_SAFE_INTEGER, startMs: e.startMs ?? 0, endMs: e.endMs ?? 0, channel: e.channel ?? null, language: e.language ?? null, text: e.text!, timing: e.timing }));
    }
    if (e.type === "transcript.gap") setGaps((g) => [...g, { startMs: e.startMs ?? 0, endMs: e.endMs ?? null, channel: e.channel, reason: e.reason }]);
    if (e.type.startsWith("alert.")) { raised.reload(); report.reload(); }
  });
  const lines = fresh.reduce(addLine, saved.data?.segments ?? []);
  const known = new Set((saved.data?.gaps ?? []).map((g) => `${g.channel}:${g.startMs}`));
  const allGaps = [...(saved.data?.gaps ?? []), ...gaps.filter((g) => !known.has(`${g.channel}:${g.startMs}`))];
  const interim = over(session) ? [] : Object.entries(partial);
  const unknown = [...lines, ...interim.map(([channel]) => ({ channel }))].some((l) => !SIDES.includes(l.channel as Side));
  const silenceTitle = pipeline?.sides.some((s) => s.stage === "provider_unavailable") ? t("Nothing is being transcribed") : t("No words yet");
  const empty = !lines.length && !allGaps.length && !interim.length;
  return (
    <>
      {raised.error && !raised.data && <ErrorNote error={raised.error} retry={raised.reload} />}
      {raised.data && raised.data.alerts.length > 0 && <CallAlerts list={raised.data.alerts} findings={findings.data ?? undefined} error={raised.error ?? findings.error} onChanged={raised.reload} />}
      <Panel title={over(session) ? t("Transcript") : t("Live transcript")} note={<><MachineNote estimated />{marks.size > 0 && <p className="text-sm text-muted-foreground">{t("Marked words are the exact words the AI quoted.")}</p>}</>} flush
        actions={<span className="flex flex-wrap items-center gap-2"><StandInTag model={session.transcribedBy.find((x) => x.model)?.model} /><Button size="sm" variant="outline" aria-pressed={mixed} onClick={() => setMixed(!mixed)}>{t(mixed ? "Show side by side" : "Show as one conversation")}</Button><ToneTag view={{ label: `${speech.by ? `${speech.by}: ` : ""}${speech.state}`, tone: speech.tone }} /></span>}>
        {saved.error && <div className="p-4"><ErrorNote error={saved.error} retry={saved.reload} /></div>}
        {saved.loading ? <Loading /> : empty ? <Empty title={over(session) ? t("No words were transcribed") : silenceTitle}>{over(session) ? t("There is nothing to read for this call.") : silenceView(pipeline, lang)}</Empty> : (
          <div role="log" aria-label={t("Transcript lines")} aria-live="off" className={mixed ? "" : "grid divide-y lg:grid-cols-2 lg:divide-x lg:divide-y-0"}>
            {(mixed ? [null] : unknown ? [...SIDES, ""] : SIDES).map((side) => {
              const mine = (channel: string | null | undefined) => side === null || (side === "" ? !SIDES.includes(channel as Side) : channel === side);
              const state = pipeline?.sides.find((x) => x.side === side);
              return (
                <SideWords key={side ?? "all"} title={side === null ? null : l(sideLabel(side))} state={state && !over(session) ? stageView(state, lang) : null}
                  lines={lines.filter((x) => mine(x.channel))} gaps={allGaps.filter((g) => mine(g.channel) || (!g.channel && side !== ""))} marks={marks} start={session.captureStartedAt} interim={interim.filter(([c]) => mine(c))} />
              );
            })}
          </div>
        )}
      </Panel>
    </>
  );
}

function Listen({ id, session }: { id: string; session: LiveSessionDetail }) {
  const { t } = useWords();
  const room = useRef<Room | null>(null);
  const audio = useRef<HTMLDivElement>(null);
  const [on, setOn] = useState(false);
  const [hearing, setHearing] = useState(0);
  const { busy, error, run } = useAction();
  const allowed = session.monitoring === "monitored" && ["ready", "active"].includes(session.status);
  const stop = () => { void room.current?.disconnect(); room.current = null; audio.current?.replaceChildren(); setOn(false); setHearing(0); };
  useEffect(() => () => { void room.current?.disconnect(); }, []);
  const start = () => run(async () => {
    const { token, url } = await live.listen(id);
    const { Room: LiveRoom, RoomEvent, Track } = await import("livekit-client");
    const r = new LiveRoom();
    r.on(RoomEvent.TrackSubscribed, (track) => { if (track.kind === Track.Kind.Audio) { audio.current?.append(track.attach()); setHearing((n) => n + 1); } });
    r.on(RoomEvent.TrackUnsubscribed, (track) => { track.detach().forEach((x) => x.remove()); setHearing((n) => Math.max(0, n - 1)); });
    r.on(RoomEvent.Disconnected, () => { if (room.current === r) stop(); });
    room.current = r;
    try { await r.connect(url, token); await r.startAudio(); } catch { stop(); throw new ApiError(0, "Could not join the call's audio. Check that LiveKit is running."); }
    setOn(true);
  });
  return (
    <Panel title={t("Listen")} note={t("You are not heard by either side. That you listened is logged.")}>
      <div ref={audio} />
      {on ? <div className="flex items-center gap-3"><Button variant="outline" onClick={stop}>{t("Stop listening")}</Button><span role="status" className="text-sm text-muted-foreground">{t(!hearing ? "Joined. No audio yet" : hearing === 1 ? "Hearing one side" : "Hearing both sides")}</span></div>
        : <Button variant="outline" disabled={!allowed || busy} onClick={() => void start()}>{busy ? <Busy /> : <Headphones />}{t("Listen to the call")}</Button>}
      {!allowed && !on && <p className="mt-2 text-sm text-muted-foreground">{t("Possible once capture is confirmed.")}</p>}
      {error && <ErrorNote className="mt-3" error={error} />}
    </Panel>
  );
}
