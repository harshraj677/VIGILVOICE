"use client";
import { Search } from "lucide-react";
import { useEffect, useEffectEvent, useMemo, useRef, useState } from "react";
import { Empty, ErrorNote, Facts, Loading, Panel, Select, SeverityTag } from "@/components/bits";
import { MarkedLine } from "@/components/marked-line";
import { Input } from "@/components/ui/input";
import { dashboard, live, recordings } from "@/lib/api/endpoints";
import { ApiError } from "@/lib/api/client";
import { VoiceTag } from "@/components/voice";
import type { CallReport, Gap, Line, VoiceLine } from "@/lib/api/types";
import { categoryLabel, failureText, languageLabel, position, sideLabel, timeOfDay, waitingText, when, words } from "@/lib/format";
import { useLiveEvent } from "@/lib/live";
import { useWords } from "@/lib/language";
import { marksOf, pieces, worst, type Mark } from "@/lib/marks";
import { useLoad } from "@/lib/use-load";
import { cn } from "@/lib/utils";

export function MachineNote({ estimated }: { estimated?: boolean }) {
  const { t } = useWords();
  return <p className="text-sm text-muted-foreground">{t("Machine transcript. It can mishear words, names and languages; check the audio before relying on it.")}{estimated && ` ${t("Times marked ≈ are estimates: the speech service gave none.")}`}</p>;
}

export function Marked({ text, find, marks }: { text: string; find: string; /** Where the server found the words, or a name that sounds like them. */ marks?: { start: number; end: number }[] }) {
  if (marks?.length) return pieces(text, [], "", marks).map((p, i) => (p.found ? <mark key={i} className="rounded-xs bg-gold/40">{p.text}</mark> : <span key={i}>{p.text}</span>));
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
  const { t } = useWords();
  const text = `${approximate ? "≈ " : ""}${position(ms)}`;
  return onTime
    ? <button type="button" className="self-start text-left text-sm text-primary tabular-nums underline decoration-input underline-offset-3" onClick={() => onTime(ms)} aria-label={t("Play from {time}", { time: position(ms) })}>{text}</button>
    : <span className="text-sm text-muted-foreground tabular-nums">{text}</span>;
}

type Row = { at: number; line: Line } | { at: number; gap: Gap };
const EDGE = { critical: "shadow-[inset_4px_0_0_var(--risk-critical)]", high: "shadow-[inset_4px_0_0_var(--risk-high)]", medium: "shadow-[inset_4px_0_0_var(--risk-medium)]", low: "shadow-[inset_4px_0_0_var(--risk-low)]", info: "shadow-[inset_4px_0_0_var(--border)]" };
export function Lines({ lines, gaps = [], marks, voices, find = "", onTime, onQuote, approximate, start, narrow }: {
  lines: Line[]; gaps?: Gap[];
  marks?: Map<string, Mark[]>; /** How each line sounded. A calm voice is not named. */ voices?: Map<string, VoiceLine>; find?: string; onTime?: (ms: number) => void; onQuote?: (ms: number, findingId: string, endMs?: number) => void; approximate?: boolean;
  /** When capture began: lines then also show the time of day. */ start?: string | null; /** One side only, in half the width. */ narrow?: boolean;
}) {
  const { lang, t, l } = useWords();
  const rows = useMemo<Row[]>(() => [
    ...lines.map((line) => ({ at: line.startMs, line })), ...gaps.map((gap) => ({ at: gap.startMs, gap })),
  ].sort((a, b) => a.at - b.at), [lines, gaps]);
  return (
    <ol>
      {rows.map((row, i) => {
        if ("gap" in row) {
          return (
            <li key={`g${i}`} className="border-y border-dashed border-input bg-muted/50 px-4 py-1.5 text-sm text-muted-foreground">
              {t(row.gap.endMs ? "Not transcribed from {from} to {to}" : "Not transcribed from {from}", { from: position(row.gap.startMs), to: position(row.gap.endMs) })}{row.gap.channel ? `, ${l(sideLabel(row.gap.channel)).toLowerCase()}` : ""}. {t("Words may be missing here.")}
            </li>
          );
        }
        const { line } = row;
        const quotes = marks?.get(line.id) ?? [];
        const mark = worst(quotes);
        const emotion = voices?.get(line.id)?.emotion;
        return (
          <li key={line.id} data-line={line.id} className={cn("grid grid-cols-[4.5rem_minmax(0,1fr)] gap-x-3 px-4 py-2", !narrow && "sm:grid-cols-[4.5rem_8rem_minmax(0,1fr)]", mark && EDGE[mark.severity])}>
            {start ? <span className="text-sm text-muted-foreground tabular-nums" title={t("{time} into the call", { time: position(line.startMs) })}>{line.timing === "provider" ? "" : "≈ "}{timeOfDay(new Date(Date.parse(start) + line.startMs).toISOString())}</span>
              : <LineTime ms={line.startMs} approximate={approximate} onTime={onTime} />}
            {!narrow && <span className={cn("text-sm font-semibold", line.channel === "outside" ? "text-gold-ink" : line.channel === "inmate" ? "text-primary" : "text-muted-foreground")}>{line.speaker ?? l(sideLabel(line.channel))}</span>}
            <div className="max-sm:col-start-2">
              <p lang={line.language ?? undefined} className="break-words"><MarkedLine text={line.text} marks={quotes} find={find} onPlay={onQuote} /></p>
              {start && <p className="text-xs text-muted-foreground">{narrow && `${l(sideLabel(line.channel))}. `}{t("Final words")}. {languageLabel(line.language, lang)}</p>}
              {mark && <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-muted-foreground"><SeverityTag severity={mark.severity} />{[...new Set(quotes.map((q) => l(categoryLabel(q.category))))].join(", ")}</p>}
              {emotion && emotion !== "calm" && <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-muted-foreground"><VoiceTag emotion={emotion} />{t("in the voice")}</p>}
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

/** A finished or running transcript of any call, with its search and the quotes of its report. */
export function TranscriptView({ callId, report, onTime, onQuote, onChanged }: {
  callId: string; report: CallReport | null; onTime?: (ms: number) => void; onQuote?: (ms: number, findingId: string, endMs?: number) => void; /** The call moved on, so its report may have too. */ onChanged?: () => void;
}) {
  const { lang, t, tn, l } = useWords();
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
  const marks = useMemo(() => marksOf(report), [report]);
  const voices = useMemo(() => new Map(report?.voice?.lines.map((v) => [v.segment_id, v])), [report]);
  const about = useLoad(`about:${callId}:${version}`, (signal) => dashboard.call(callId, signal));
  // "Analyse again" is pressed in the report above, which then waits for this to see the end.
  const running = report?.analysis === "in_progress";
  const listening = analysis.data?.voice === "in_progress" || (analysis.data?.voice === "not_started" && !waiting && analysis.data.callStatus !== "failed");
  const busy = waiting || running || listening || analysis.data?.analysis === "in_progress";
  const { reload: again } = status;
  const { reload: analysisAgain } = analysis;
  const moved = useEffectEvent(() => onChanged?.());
  // The analysis can end between two looks. The report is then the only one that has not heard.
  const missed = useEffectEvent(() => { if (running && analysis.data && analysis.data.analysis !== "in_progress") moved(); });
  useEffect(() => { if (running) analysisAgain(); }, [running, analysisAgain]);
  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(() => { missed(); again(); analysisAgain(); }, 4000);
    return () => clearInterval(timer);
  }, [busy, again, analysisAgain]);
  const state = `${status.data?.callStatus}:${analysis.data?.analysis}:${analysis.data?.voice}`;
  useEffect(() => { moved(); }, [state]);
  useLiveEvent((e) => {
    if (e.callId !== callId) return;
    if (e.type.startsWith("alert.")) analysisAgain();
    if (e.type === "transcript.final" || e.type === "transcript.gap") content.reload();
  });

  const query = find.trim().toLowerCase();
  const data = content.data;
  const shown = useMemo(() => (data?.lines ?? []).filter((l) =>
    (!query || l.text.toLowerCase().includes(query)) && (!side || l.channel === side) && (!only || marks.has(l.id))),
  [data, query, side, only, marks]);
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
          [t("Call"), <span key="c" className="font-mono text-xs">{callId}</span>],
          [t("Transcription"), status.data.transcription?.waitingToRetry ? t("Waiting to try again") : l(words(status.data.transcription?.status ?? status.data.callStatus))],
          [t("AI analysis"), analysis.data ? l(ANALYSIS[analysis.data.analysis] ?? analysis.data.analysis) : analysis.error ? t("Could not be read") : t("Reading…")],
          [t("Findings"), analysis.data ? t("{n} to review, {m} reviewed", { n: analysis.data.detections.pendingReview, m: analysis.data.detections.reviewed }) : "–"],
          ...(about.data ? [[t("Source"), about.data.source === "live" ? t("Live call") : t("Uploaded recording")], [about.data.source === "live" ? t("Call started") : t("Recorded"), when(about.data.startedAt, lang)],
            [t("Authority"), about.data.authorityRef ?? t("None recorded")], [t("Line times"), !about.data.timing ? t("None yet") : about.data.timing === "provider" ? t("From the speech service, not checked by ear") : t("Estimated")]] as [string, React.ReactNode][] : []),
          ...(data?.head ? [[t("Version"), `${data.head.version} (${data.head.modelName})`], [t("Length"), position(data.head.durationMs)],
            [t("Languages"), data.head.detectedLanguages?.map((x) => languageLabel(x, lang)).join(", ") || t("Not identified")]] as [string, React.ReactNode][] : []),
        ]} />
      </Panel>
      {failed && <ErrorNote error={new ApiError(0, "Transcription failed. This call has not been fully screened, so having no alerts says nothing about it.")} note={failureText(status.data.failureReason, status.data.transcription?.errorCode, lang)} />}
      <Panel title={t("Transcript")} note={<><MachineNote estimated={rough} />{lang !== "en" && <p className="text-sm">{t("The lines are the original words of the call and are not translated.")}</p>}{marks.size > 0 && <p className="text-sm text-muted-foreground">{t("Marked words are the AI's exact quotes.")}{onQuote && ` ${t("Select one to hear it.")}`}</p>}</>} flush>
        {content.error ? <div className="p-4"><ErrorNote error={content.error} retry={content.reload} /></div>
          : content.loading ? <Loading rows={6} />
            : !data?.lines.length ? (
              <Empty title={waiting ? t("Transcription is not finished") : failed ? t("No transcript") : t("No words were transcribed")}>
                {waiting ? status.data.callStatus === "queued" || status.data.waitingReason ? waitingText(status.data.waitingReason, lang) : t("This page checks again every few seconds.") : t("There is nothing to read for this call.")}
              </Empty>
            ) : (
              <>
                <div className="flex flex-wrap items-end gap-3 border-b p-4">
                  <div className="relative min-w-52 flex-1">
                    <Search className="absolute top-2.5 left-2.5 size-4 text-muted-foreground" aria-hidden />
                    <Input type="search" aria-label={t("Search this transcript")} placeholder={t("Search this transcript")} className="bg-card pl-8" value={find} onChange={(e) => setFind(e.target.value)} />
                  </div>
                  {twoSided && <Select hideLabel label={t("Speaker")} value={side} onChange={setSide} options={[["", t("Both sides")], ["inmate", t("Prisoner")], ["outside", t("Outside party")]]} />}
                  <Select hideLabel label={t("Lines")} value={only} onChange={setOnly} options={[["", t("All lines")], ["flagged", t("Lines with findings")]]} />
                  <p role="status" className="py-2 text-sm text-muted-foreground">{filtered ? t("{n} of {m} lines", { n: shown.length, m: data.lines.length }) : tn(data.lines.length, "{n} line", "{n} lines")}</p>
                </div>
                {shown.length ? <div className="max-h-[70vh] overflow-y-auto py-2" tabIndex={0} role="region" aria-label={t("Transcript lines")}><Lines lines={shown} gaps={filtered ? [] : data.gaps} marks={marks} voices={voices} find={query} onTime={onTime} onQuote={onQuote} approximate={rough} /></div>
                  : <Empty title={t("No line matches")}>{t("Try fewer letters, or show both sides.")}</Empty>}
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
