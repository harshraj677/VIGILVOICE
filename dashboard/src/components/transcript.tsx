"use client";
import { Flag as FlagIcon, Search } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTable } from "@/components/alert-table";
import { Empty, ErrorNote, Facts, Loading, Panel, Select, SeverityTag } from "@/components/bits";
import { Input } from "@/components/ui/input";
import { alerts, dashboard, live, recordings } from "@/lib/api/endpoints";
import { ApiError } from "@/lib/api/client";
import type { Gap, Line } from "@/lib/api/types";
import { useFindings, type Flag } from "@/lib/calls";
import { categoryLabel, failureText, languageLabel, plural, position, sideLabel, timeOfDay, waitingText, when, words } from "@/lib/format";
import { useLiveEvent } from "@/lib/live";
import { useLoad } from "@/lib/use-load";
import { cn } from "@/lib/utils";

/** A span, because a panel puts its note in a paragraph. */
export const MachineNote = ({ estimated }: { estimated?: boolean }) => (
  <span className="text-sm text-muted-foreground">Machine transcript. It can mishear words, names and languages; check the audio before relying on it.{estimated && " Times marked ≈ are estimates: the speech service gave none."}</span>
);

export function Marked({ text, find }: { text: string; find: string }) {
  if (!find) return text;
  const parts: React.ReactNode[] = [];
  const low = text.toLowerCase();
  let from = 0;
  // Lower case can change a text's length in a few scripts; then nothing is marked.
  if (low.length !== text.length) return text;
  for (let at = low.indexOf(find); at !== -1; at = low.indexOf(find, from)) {
    parts.push(text.slice(from, at), <mark key={at} className="rounded-xs bg-gold/40">{text.slice(at, at + find.length)}</mark>);
    from = at + find.length;
  }
  return <>{parts}{text.slice(from)}</>;
}

/** A line's time: a button when the call can be played from there. */
export function LineTime({ ms, approximate, onTime }: { ms: number; approximate?: boolean; onTime?: (ms: number) => void }) {
  const text = `${approximate ? "≈ " : ""}${position(ms)}`;
  return onTime
    ? <button type="button" className="self-start text-left text-sm text-primary tabular-nums underline decoration-input underline-offset-3" onClick={() => onTime(ms)} aria-label={`Play from ${position(ms)}`}>{text}</button>
    : <span className="text-sm text-muted-foreground tabular-nums">{text}</span>;
}

type Row = { at: number; line: Line } | { at: number; gap: Gap };
export function Lines({ lines, gaps = [], flags, find = "", onTime, approximate, start, narrow }: {
  lines: Line[]; gaps?: Gap[]; flags?: Map<string, Flag> | null; find?: string; onTime?: (ms: number) => void; approximate?: boolean;
  /** When capture began: lines then also show the time of day. */ start?: string | null; /** One side only, in half the width. */ narrow?: boolean;
}) {
  const rows = useMemo<Row[]>(() => [
    ...lines.map((line) => ({ at: line.startMs, line })), ...gaps.map((gap) => ({ at: gap.startMs, gap })),
  ].sort((a, b) => a.at - b.at), [lines, gaps]);
  return (
    <ol>
      {rows.map((row, i) => {
        if ("gap" in row) {
          return (
            <li key={`g${i}`} className="border-y border-dashed border-input bg-muted/50 px-4 py-1.5 text-sm text-muted-foreground">
              Not transcribed from {position(row.gap.startMs)}{row.gap.endMs ? ` to ${position(row.gap.endMs)}` : ""}{row.gap.channel ? `, ${sideLabel(row.gap.channel).toLowerCase()}` : ""}. Words may be missing here.
            </li>
          );
        }
        const { line } = row;
        const flag = flags?.get(line.id);
        return (
          <li key={line.id} className={cn("grid grid-cols-[4.5rem_minmax(0,1fr)] gap-x-3 px-4 py-2", !narrow && "sm:grid-cols-[4.5rem_8rem_minmax(0,1fr)]", flag && "bg-gold-soft shadow-[inset_4px_0_0_var(--gold)]")}>
            {start ? <span className="text-sm text-muted-foreground tabular-nums" title={`${position(line.startMs)} into the call`}>{line.timing === "provider" ? "" : "≈ "}{timeOfDay(new Date(Date.parse(start) + line.startMs).toISOString())}</span>
              : <LineTime ms={line.startMs} approximate={approximate} onTime={onTime} />}
            {!narrow && <span className={cn("text-sm font-semibold", line.channel === "outside" ? "text-gold-ink" : line.channel === "inmate" ? "text-primary" : "text-muted-foreground")}>{line.speaker ?? sideLabel(line.channel)}</span>}
            <div className="max-sm:col-start-2">
              <p lang={line.language ?? undefined} className="break-words"><Marked text={line.text} find={find} /></p>
              {start && <p className="text-xs text-muted-foreground">{narrow && `${sideLabel(line.channel)}. `}Final, {line.language ? languageLabel(line.language) : "language not identified"}</p>}
              {flag && <p className="mt-1 flex flex-wrap items-center gap-2 text-sm"><FlagIcon className="size-3.5" aria-hidden /><SeverityTag severity={flag.severity} />{categoryLabel(flag.category)} {flag.listed ? "(exact match)" : flag.standIn ? "(test stand-in)" : "(AI finding)"}</p>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

const ANALYSIS: Record<string, string> = {
  not_analysed: "Not analysed", not_started: "Not started", in_progress: "In progress", incomplete: "Incomplete: parts could not be analysed", done: "Finished",
};
export const PENDING = ["queued", "transcribing", "analysing", "running", "pending"];

/** A finished or running transcript of any call, with its search, findings and alerts. */
export function TranscriptView({ callId, onTime }: { callId: string; onTime?: (ms: number) => void }) {
  const [find, setFind] = useState("");
  const [side, setSide] = useState("");
  const [only, setOnly] = useState("");
  const status = useLoad(`status:${callId}`, (signal) => recordings.status(callId, signal));
  const waiting = Boolean(status.data && (PENDING.includes(status.data.callStatus) || PENDING.includes(status.data.transcription?.status ?? "")));
  const version = status.data?.currentVersion ?? 0;
  const content = useLoad(status.data && `transcript:${callId}:${version}:${status.data.callStatus}`, async (signal) => {
    try {
      const head = await recordings.transcript(callId, signal);
      return { head, gaps: head.gaps ?? [], lines: await recordings.lines(callId, head.version, signal), live: false };
    } catch (e) {
      if (!(e instanceof ApiError && e.code === "no_transcript")) throw e;
      // A call still in progress keeps its lines in the live store. An upload has none there.
      const running = await live.transcript(callId, signal).catch((x) => { if (x instanceof ApiError && x.status === 404) return null; throw x; });
      return running && { head: null, gaps: running.gaps, lines: running.segments, live: true };
    }
  });
  const analysis = useLoad(`analysis:${callId}:${status.data?.callStatus}`, (signal) => recordings.analysis(callId, signal));
  const flagged = useLoad(`call-alerts:${callId}`, (signal) => alerts.list({ callId, limit: 50 }, signal));
  const flags = useFindings(callId).data?.flags;
  const about = useLoad(`about:${callId}:${version}`, (signal) => dashboard.call(callId, signal));
  const busy = waiting || analysis.data?.analysis === "in_progress";
  const { reload: again } = status;
  const { reload: analysisAgain } = analysis;
  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(() => { again(); analysisAgain(); }, 4000);
    return () => clearInterval(timer);
  }, [busy, again, analysisAgain]);
  useLiveEvent((e) => {
    if (e.callId !== callId) return;
    if (e.type.startsWith("alert.")) { flagged.reload(); analysisAgain(); }
    if (e.type === "transcript.final" || e.type === "transcript.gap") content.reload();
  });

  const query = find.trim().toLowerCase();
  const data = content.data;
  const shown = useMemo(() => (data?.lines ?? []).filter((l) =>
    (!query || l.text.toLowerCase().includes(query)) && (!side || l.channel === side) && (!only || flags?.has(l.id))),
  [data, query, side, only, flags]);
  if (status.error) return <ErrorNote error={status.error} retry={status.reload} />;
  if (!status.data) return <Loading />;
  const failed = status.data.callStatus === "failed" || status.data.transcription?.status === "failed";
  const twoSided = data?.lines.some((l) => l.channel === "inmate" || l.channel === "outside");
  const filtered = Boolean(query || side || only);
  // Unless the backend says that the times were measured, they are shown as estimates.
  const rough = data?.live || about.data?.timing !== "provider";

  return (
    <div className="space-y-4">
      <Panel>
        <Facts items={[
          ["Call", <span key="c" className="font-mono text-xs">{callId}</span>],
          ["Transcription", status.data.transcription?.waitingToRetry ? "Waiting to try again" : words(status.data.transcription?.status ?? status.data.callStatus)],
          ["AI analysis", analysis.data ? ANALYSIS[analysis.data.analysis] ?? analysis.data.analysis : analysis.error ? "Could not be read" : "Reading…"],
          ["Findings", analysis.data ? `${analysis.data.detections.pendingReview} to review, ${analysis.data.detections.reviewed} reviewed` : "–"],
          ...(about.data ? [["Source", about.data.source === "live" ? "Live call" : "Uploaded recording"], [about.data.source === "live" ? "Call started" : "Recorded", when(about.data.startedAt)],
            ["Authority", about.data.authorityRef ?? "None recorded"], ["Line times", !about.data.timing ? "None yet" : about.data.timing === "provider" ? "From the speech service, not checked by ear" : "Estimated"]] as [string, React.ReactNode][] : []),
          ...(data?.head ? [["Version", `${data.head.version} (${data.head.modelName})`], ["Length", position(data.head.durationMs)],
            ["Languages", data.head.detectedLanguages?.map(languageLabel).join(", ") || "Not identified"]] as [string, React.ReactNode][] : []),
        ]} />
      </Panel>
      {failed && <ErrorNote error={new ApiError(0, `Transcription failed: ${failureText(status.data.failureReason, status.data.transcription?.errorCode)}. This call has not been fully screened, so having no alerts says nothing about it.`)} />}
      {flagged.data && flagged.data.alerts.length > 0 && <Panel title="Alerts from this call" flush><AlertTable alerts={flagged.data.alerts} compact /></Panel>}
      <Panel title="Transcript" note={<MachineNote estimated={rough} />} flush>
        {content.error ? <div className="p-4"><ErrorNote error={content.error} retry={content.reload} /></div>
          : content.loading ? <Loading rows={6} />
            : !data?.lines.length ? (
              <Empty title={waiting ? "Transcription is not finished" : failed ? "No transcript" : "No words were transcribed"}>
                {waiting ? status.data.callStatus === "queued" || status.data.waitingReason ? waitingText(status.data.waitingReason) : "This page checks again every few seconds." : "There is nothing to read for this call."}
              </Empty>
            ) : (
              <>
                <div className="flex flex-wrap items-end gap-3 border-b p-4">
                  <div className="relative min-w-52 flex-1">
                    <Search className="absolute top-2.5 left-2.5 size-4 text-muted-foreground" aria-hidden />
                    <Input type="search" aria-label="Search this transcript" placeholder="Search this transcript" className="bg-card pl-8" value={find} onChange={(e) => setFind(e.target.value)} />
                  </div>
                  {twoSided && <Select hideLabel label="Speaker" value={side} onChange={setSide} options={[["", "Both sides"], ["inmate", "Prisoner"], ["outside", "Outside party"]]} />}
                  <Select hideLabel label="Lines" value={only} onChange={setOnly} options={[["", "All lines"], ["flagged", "Lines with findings"]]} />
                  <p role="status" className="py-2 text-sm text-muted-foreground">{filtered ? `${shown.length} of ${data.lines.length} lines` : plural(data.lines.length, "line")}</p>
                </div>
                {shown.length ? <div className="max-h-[70vh] overflow-y-auto py-2" tabIndex={0} role="region" aria-label="Transcript lines"><Lines lines={shown} gaps={filtered ? [] : data.gaps} flags={flags} find={query} onTime={onTime} approximate={rough} /></div>
                  : <Empty title="No line matches">Try fewer letters, or show both sides.</Empty>}
              </>
            )}
      </Panel>
    </div>
  );
}

/** Follows new lines unless the officer has scrolled up. */
export function useFollow(count: unknown) {
  const box = useRef<HTMLDivElement>(null);
  const [follow, setFollow] = useState(true);
  useEffect(() => { if (follow && box.current) box.current.scrollTop = box.current.scrollHeight; }, [count, follow]);
  return {
    box, follow,
    onScroll: () => { const b = box.current; if (b) setFollow(b.scrollHeight - b.scrollTop - b.clientHeight < 60); },
    jump: () => setFollow(true),
  };
}
