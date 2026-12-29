"use client";
import { ArrowLeft, Headphones, Plus, Square } from "lucide-react";
import type { Room } from "livekit-client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTable } from "@/components/alert-table";
import { Ask } from "@/components/ask";
import { Busy, Empty, ErrorNote, Facts, Loading, MonitoringTag, PageHeader, Panel, Select, TextLink, Unavailable } from "@/components/bits";
import { Lines, MachineNote, useFollow } from "@/components/transcript";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ApiError } from "@/lib/api/client";
import { alerts, dashboard, live, recordings, spoken } from "@/lib/api/endpoints";
import type { Gap, Line, LiveSessionDetail, Side } from "@/lib/api/types";
import { monitoringView, shortId, sideLabel, timeOfDay, when, words } from "@/lib/format";
import { useListWords } from "@/lib/list-words";
import { useLive, useLiveEvent, useRefreshOnReconnect } from "@/lib/live";
import { addLine } from "@/lib/live-core";
import { marksOf } from "@/lib/marks";
import { useAction, useLoad, usePages } from "@/lib/use-load";
import { useWords } from "@/lib/language";

const transcription = (s: { transcription: string | null }) => !s.transcription ? "Not started" : s.transcription === "ok" ? "Working" : words(s.transcription); // for `l`
const over = (s: { status: string }) => s.status === "ended" || s.status === "ending";

export default function LivePage() {
  const { t } = useWords();
  const id = useSearchParams().get("id");
  return <><title>{`${t("Live monitoring")} · VIGILVOICE`}</title>{id ? <Call key={id} id={id} /> : <Sessions />}</>;
}

function Sessions() {
  const { lang, t, l } = useWords();
  const router = useRouter();
  const { health } = useLive();
  const [show, setShow] = useState("open");
  const [starting, setStarting] = useState(false);
  const list = usePages("sessions", async (cursor, signal) => {
    const page = await live.list({ limit: 50, cursor }, signal);
    return { items: page.sessions, nextCursor: page.nextCursor };
  });
  const { reload } = list;
  useRefreshOnReconnect(reload);
  useLiveEvent((e) => { if (e.type.startsWith("session.")) reload(); });
  // A silent worker sends no event, so the state is also read again now and then.
  useEffect(() => { const t = setInterval(reload, 20_000); return () => clearInterval(t); }, [reload]);
  const rows = list.items?.filter((s) => show === "all" || over(s) === (show === "ended"));
  return (
    <>
      <PageHeader title={t("Live monitoring")} actions={<Button variant="brand" onClick={() => setStarting(true)}><Plus />{t("Start a call")}</Button>}>{t("Calls in progress and what is really being captured. A call counts as monitored only while capture is confirmed.")}</PageHeader>
      {starting && <StartCall onClose={() => setStarting(false)} onStarted={(id) => router.push(`/live?id=${id}`)} />}
      <Panel title={t("Calls")} flush actions={<Select hideLabel label={t("Show")} value={show} onChange={setShow} options={[["open", t("In progress")], ["ended", t("Ended")], ["all", t("All")]]} />}>
        {list.error && <div className="p-4"><ErrorNote error={list.error} retry={reload} /></div>}
        {list.loading ? <Loading /> : rows && !rows.length ? <Empty title={show === "open" ? t("No call is in progress") : t("No calls to show")}>{health?.captureAvailable === false ? t("Capture is not running, so a monitored call cannot start.") : t("A call appears here as soon as it is created.")}</Empty> : rows && (
          <Table>
            <TableHeader><TableRow><TableHead className="pl-4">{t("Call")}</TableHead><TableHead>{t("Monitoring")}</TableHead><TableHead>{t("Transcription")}</TableHead><TableHead className="max-md:hidden">{t("Created")}</TableHead><TableHead className="pr-4 max-md:hidden">{t("Ended")}</TableHead></TableRow></TableHeader>
            <TableBody>{rows.map((s) => (
              <TableRow key={s.sessionId}>
                <TableCell className="pl-4"><TextLink href={`/live?id=${s.sessionId}`}><span className="font-mono text-sm">{shortId(s.sessionId)}</span></TextLink>
                  <span className="block text-xs text-muted-foreground md:hidden">{when(s.createdAt, lang)}{s.endedAt && <>, {t("Ended")}: {when(s.endedAt, lang)}</>}</span></TableCell>
                <TableCell><MonitoringTag session={s} /></TableCell><TableCell>{l(s.monitored ? transcription(s) : "None")}</TableCell>
                <TableCell className="max-md:hidden">{when(s.createdAt, lang)}</TableCell><TableCell className="pr-4 max-md:hidden">{s.endedAt ? when(s.endedAt, lang) : "–"}</TableCell>
              </TableRow>))}</TableBody>
          </Table>
        )}
        {list.hasMore && <div className="border-t p-3 text-center"><Button variant="outline" onClick={list.more}>{t("Load older calls")}</Button></div>}
      </Panel>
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
  const { connection, health } = useLive();
  const session = useLoad(`session:${id}`, (signal) => live.get(id, signal));
  const act = useAction();
  const [ending, setEnding] = useState(false);
  const { reload } = session;
  useRefreshOnReconnect(reload);
  useLiveEvent((e) => { if (e.callId === id && e.type.startsWith("session.")) reload(); });
  const s = session.data;
  const finished = !s || s.status === "ended";
  useEffect(() => { if (finished) return; const t = setInterval(reload, 15_000); return () => clearInterval(t); }, [finished, reload]);
  const back = <Button asChild variant="ghost" size="sm" className="mb-2"><Link href="/live"><ArrowLeft />{t("All calls")}</Link></Button>;
  if (!s) return <>{back}{session.error ? <ErrorNote error={session.error} retry={reload} /> : <Panel flush><Loading rows={6} /></Panel>}</>;

  // An old answer must not keep saying "monitored" once the screen has lost touch.
  const unsure = !over(s) && (connection !== "online" || Boolean(session.error) || !health?.captureAvailable);
  const view = unsure && s.monitoring === "monitored" ? { label: t("Not confirmed"), detail: t("This screen has lost touch with the service, so it cannot say whether the call is being captured."), tone: "bad" } : monitoringView(s, lang);
  const act1 = (fn: () => Promise<unknown>) => () => void act.run(async () => { try { await fn(); } finally { reload(); } });
  const tone = { good: "border-good/40 bg-good-soft text-good", wait: "border-gold/50 bg-gold-soft text-gold-ink", bad: "border-high/40 bg-high-soft text-high", quiet: "bg-muted text-muted-foreground" }[view.tone];
  return (
    <>
      {back}
      {ending && <Ask title={t("End this call")} submit={t("End call")} destructive onClose={() => setEnding(false)} description={t("Both people are disconnected at once. This cannot be undone.")} fields={[]} onSubmit={async () => { try { await live.end(id); } finally { reload(); } }} />}
      <PageHeader title={t("Call {id}", { id: shortId(id) })} actions={!over(s) && <Button variant="destructive" onClick={() => setEnding(true)}><Square />{t("End call")}</Button>} />
      <div className="space-y-4">
        <div role="status" className={`rounded-lg border px-4 py-3 ${tone}`}><p className="text-lg font-semibold">{view.label}</p><p>{view.detail}{s.failure && ` ${t("Reason: {reason}.", { reason: l(words(s.failure)) })}`}</p></div>
        {act.error && <ErrorNote error={act.error} />}
        <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_22rem]">
          <div className="min-w-0 space-y-4 xl:order-1">
            {!s.monitored ? <Unavailable title={t("Private call")}>{t("There is no transcript, no audio and no listening. The contact is privileged, or their entry on record leaves it unclear.")}</Unavailable> : <Captions id={id} session={s} />}
          </div>
          <div className="space-y-4 xl:order-2">
            {s.monitored && !over(s) && (
              <Panel title={t("Before capture starts")} note={t("Record that each side heard the monitoring notice.")}>
                <ul className="space-y-2">{(["inmate", "outside"] as Side[]).map((side) => (
                  <li key={side} className="flex items-center justify-between gap-2"><span>{l(sideLabel(side))}</span>
                    {s.notice[side] ? <span className="text-sm text-good">{t("Heard at {time}", { time: timeOfDay(s.notice[side]) })}</span> : <Button size="sm" variant="outline" disabled={act.busy} onClick={act1(() => live.notice(id, side))}>{t("Record notice")}</Button>}</li>))}</ul>
              </Panel>
            )}
            {s.monitored && !over(s) && <Listen id={id} session={s} />}
            <Panel title={t("Call details")}><Facts items={[[t("Created"), when(s.createdAt, lang)], [t("Capture started"), s.captureStartedAt ? when(s.captureStartedAt, lang) : t("Not started")], [t("Transcription"), l(s.monitored ? transcription(s) : "None")],
              ...s.participants.map((p) => [l(sideLabel(p.side)), p.connected ? t("Connected") : p.joins ? t("Left the call") : t("Not joined")] as [string, string]), ...(s.endedAt ? [[t("Ended"), when(s.endedAt, lang)], [t("End reason"), s.endReason ? l(words(s.endReason)) : t("Not recorded")]] as [string, string][] : [])]} /></Panel>
          </div>
        </div>
      </div>
    </>
  );
}

function Captions({ id, session }: { id: string; session: LiveSessionDetail }) {
  const { lang, t, l } = useWords();
  const saved = useLoad(`live-text:${id}`, (signal) => live.transcript(id, signal));
  const [fresh, setFresh] = useState<Line[]>([]);
  const [gaps, setGaps] = useState<Gap[]>([]);
  const [partial, setPartial] = useState<Record<string, { text: string; startMs: number }>>({});
  const timers = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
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
      setPartial((p) => ({ ...p, [side]: { text, startMs: e.startMs ?? 0 } }));
      clearTimeout(timers.current[side]);
      timers.current[side] = setTimeout(clear, 10_000); // no longer current
    }
    if (e.type === "transcript.final") {
      clear();
      if (e.text === undefined || e.segmentId === undefined) saved.reload();
      else setFresh((l) => addLine(l, { id: String(e.segmentId), index: Number.MAX_SAFE_INTEGER, startMs: e.startMs ?? 0, endMs: e.endMs ?? 0, channel: e.channel ?? null, language: e.language ?? null, text: e.text! }));
    }
    if (e.type === "transcript.gap") setGaps((g) => [...g, { startMs: e.startMs ?? 0, endMs: e.endMs ?? null, channel: e.channel, reason: e.reason }]);
    if (e.type.startsWith("alert.")) { raised.reload(); report.reload(); }
  });
  const lines = fresh.reduce(addLine, saved.data?.segments ?? []);
  const known = new Set((saved.data?.gaps ?? []).map((g) => `${g.channel}:${g.startMs}`));
  const allGaps = [...(saved.data?.gaps ?? []), ...gaps.filter((g) => !known.has(`${g.channel}:${g.startMs}`))];
  const interim = over(session) ? [] : Object.entries(partial);
  const { box, follow, onScroll, jump } = useFollow(`${lines.length}:${interim.map(([, p]) => p.text.length).join()}`);
  const empty = !lines.length && !allGaps.length && !interim.length;
  return (
    <>
      {raised.error && <ErrorNote error={raised.error} retry={raised.reload} />}
      {raised.data && raised.data.alerts.length > 0 && <Panel title={t("Alerts on this call")} flush><AlertTable alerts={raised.data.alerts} compact /></Panel>}
      <Panel title={over(session) ? t("Transcript") : t("Live transcript")} note={<><MachineNote estimated />{marks.size > 0 && <p className="text-sm text-muted-foreground">{t("Marked words are the exact words the AI quoted.")}</p>}</>} flush>
        {saved.error && <div className="p-4"><ErrorNote error={saved.error} retry={saved.reload} /></div>}
        {saved.loading ? <Loading /> : empty ? <Empty title={over(session) ? t("No words were transcribed") : t("Nothing said yet")}>{over(session) ? t("There is nothing to read for this call.") : t("Words appear a few seconds after they are spoken, once capture is confirmed.")}</Empty> : (
          <div className="relative">
            <div ref={box} onScroll={onScroll} tabIndex={0} role="log" aria-label={t("Transcript lines")} aria-live="off" className="h-[28rem] overflow-y-auto py-2">
              <Lines lines={lines} gaps={allGaps} marks={marks} approximate />
              {interim.map(([side, p]) => <p key={side} className="grid grid-cols-[4.5rem_minmax(0,1fr)] gap-x-3 px-4 py-2 text-muted-foreground italic sm:grid-cols-[4.5rem_8rem_minmax(0,1fr)]"><span className="text-sm not-italic">{t("now")}</span><span className="text-sm font-semibold not-italic">{l(sideLabel(side))}</span><span className="max-sm:col-start-2">{p.text}…</span></p>)}
            </div>
            {!follow && <Button size="sm" className="absolute right-5 bottom-3 shadow" onClick={jump}>{t("Jump to latest")}</Button>}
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
