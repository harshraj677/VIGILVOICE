"use client";
import { Pause, Play, RotateCcw, RotateCw, Volume2, VolumeX } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { ErrorNote, Loading, Select, SeverityTag, Unavailable } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Waveform } from "@/components/waveform";
import { ApiError } from "@/lib/api/client";
import { recordings } from "@/lib/api/endpoints";
import { categoryShort, position } from "@/lib/format";
import { useLoad } from "@/lib/use-load";
import { useWords } from "@/lib/language";
import { flagAt, readPeaks, type Flag } from "@/lib/waveform";

export interface Seek { ms: number; n: number; play: boolean; /** Stop here: the end of the words chosen. */ endMs?: number }
const AFTER_MS = 600; // PROPOSED: the last word is heard whole, though its time may be a little early
/** Whether a call can be played, and playing it from a line in the transcript.
 *  `playFrom` is missing when there is no audio, so no line offers it. */
export function usePlayback(callId: string | null) {
  const [seek, setSeek] = useState<Seek | null>(null); // `n` makes a second click on one line count
  const check = useLoad(callId && `audio:${callId}`, async (signal) => { await recordings.checkAudio(callId!, signal); return true; });
  const go = useCallback((ms: number, play: boolean, endMs?: number) => setSeek((s) => ({ ms, play, endMs, n: (s?.n ?? 0) + 1 })), []);
  const from = useCallback((ms: number, endMs?: number) => go(ms, true, endMs), [go]);
  /** Ready at a position, silent until someone presses Play. */
  const cue = useCallback((ms: number) => go(ms, false), [go]);
  return { check, seek, cue, playFrom: check.data ? from : undefined };
}

/** Drawn under the controls, with where the sound is now and the length, both in milliseconds. */
type Track = (now: number | null, length: number | null) => React.ReactNode;
export type Playback = ReturnType<typeof usePlayback>;
const NONE: Flag[] = [];

export function AudioPlayer({ callId, playback: { check, seek }, track, flags = NONE }: { callId: string; playback: Playback; track?: Track; /** Drawn in the colour of their severity. */ flags?: Flag[] }) {
  const { t } = useWords();
  if (check.loading) return <Loading rows={1} label={t("Checking for audio")} />;
  if (check.error) return <div className="space-y-3"><Missing error={check.error} retry={check.reload} />{track?.(null, null)}</div>;
  return <Player key={callId} callId={callId} seek={seek} track={track} flags={flags} />;
}

function Missing({ error, retry }: { error: ApiError; retry: () => void }) {
  const { t } = useWords();
  if (error.missingRoute) return <Unavailable title={t("Playback is not available yet")}>{t("The running backend has no audio endpoint. The transcript can still be read.")}</Unavailable>;
  if (error.code === "no_audio") return <Unavailable title={t("No audio is stored for this call")}>{t("Live calls are transcribed but not recorded, and private calls are never kept.")}</Unavailable>;
  return <ErrorNote error={error} retry={retry} />;
}

function Player({ callId, seek, track, flags }: { callId: string; seek?: Seek | null; track?: Track; flags: Flag[] }) {
  const { t, l } = useWords();
  const shape = useLoad(`waveform:${callId}`, async (signal) => ({ heights: await readPeaks(await recordings.sound(callId, signal)) }));
  const audio = useRef<HTMLAudioElement>(null);
  const stop = useRef<number | null>(null); // where the chosen words end. Any other use of the controls plays on
  const [playing, setPlaying] = useState(false);
  const [now, setNow] = useState(0);
  const [length, setLength] = useState(0);
  const [rate, setRate] = useState("1");
  const [volume, setVolume] = useState(1);
  const [muted, setMuted] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const start = useCallback(() => {
    audio.current?.play().catch((e: Error) => { if (e.name !== "AbortError") setError(new ApiError(0, "This recording could not be played in this browser.")); });
  }, []);
  useEffect(() => {
    if (!seek || !audio.current) return;
    stop.current = seek.play && seek.endMs !== undefined ? (seek.endMs + AFTER_MS) / 1000 : null;
    audio.current.currentTime = Math.max(0, seek.ms / 1000 - 1); // a second of lead-in
    if (seek.play) start();
  }, [seek, start]);
  // The browser tells the time only four times a second: too seldom for a colour that follows the words.
  useEffect(() => {
    if (!playing) return;
    const timer = setInterval(() => { if (audio.current) setNow(audio.current.currentTime); }, 80);
    return () => clearInterval(timer);
  }, [playing]);
  const heights = shape.data?.heights ?? null;
  const here = flagAt(flags, now * 1000);
  const moveTo = (at: number) => { stop.current = null; setNow(at); if (audio.current) audio.current.currentTime = at; };
  const jump = (by: number) => { stop.current = null; if (audio.current) audio.current.currentTime = Math.min(length, Math.max(0, audio.current.currentTime + by)); };
  return (
    <div className="space-y-2">
      <audio ref={audio} src={recordings.audioUrl(callId)} preload="metadata" onPlay={() => { setPlaying(true); setError(null); }} onPause={() => setPlaying(false)} onWaiting={() => setWaiting(true)} onPlaying={() => setWaiting(false)} onCanPlay={() => setWaiting(false)}
        onVolumeChange={(e) => { setVolume(e.currentTarget.volume); setMuted(e.currentTarget.muted); }}
        onTimeUpdate={(e) => {
          setNow(e.currentTarget.currentTime);
          if (stop.current !== null && e.currentTarget.currentTime >= stop.current) { stop.current = null; e.currentTarget.pause(); }
        }} onSeeked={(e) => setNow(e.currentTarget.currentTime)}
        onDurationChange={(e) => setLength(Number.isFinite(e.currentTarget.duration) ? e.currentTarget.duration : 0)}
        onError={() => setError(new ApiError(0, "The recording stopped loading. Try again."))} />
      <div className="flex flex-wrap items-center gap-2">
        <Button size="icon-lg" onClick={() => { stop.current = null; if (playing) audio.current?.pause(); else start(); }} aria-label={playing ? t("Pause") : t("Play")}>{playing ? <Pause /> : <Play />}</Button>
        <Button variant="outline" size="icon" onClick={() => jump(-5)} aria-label={t("Back 5 seconds")}><RotateCcw /></Button>
        <Button variant="outline" size="icon" onClick={() => jump(5)} aria-label={t("Forward 5 seconds")}><RotateCw /></Button>
        <span className="text-sm tabular-nums">{position(now * 1000)} / {position(length * 1000)}</span>
        {/* What is being said now, in words too: a colour alone does not reach everyone. Its row is kept on a phone, so nothing jumps. */}
        {flags.length > 0 && <span data-now className="flex min-w-0 items-center gap-2 text-sm max-sm:order-last max-sm:min-h-7 max-sm:w-full sm:flex-1">
          {here && <><SeverityTag severity={here.severity} /><span className="min-w-0 truncate"><span className="font-semibold">{l(categoryShort(here.category))}</span>{here.quote && <> <q>{here.quote}</q></>}</span></>}</span>}
        <span role="status" className="text-sm text-muted-foreground">{waiting && !error ? t("Loading audio…") : ""}</span>
        <span className="ml-auto flex flex-wrap items-center gap-2">
        <Select hideLabel label={t("Speed")} value={rate} onChange={(v) => { setRate(v); if (audio.current) audio.current.playbackRate = Number(v); }} options={[["0.75", "0.75×"], ["1", "1×"], ["1.25", "1.25×"], ["1.5", "1.5×"], ["2", "2×"]]} />
        <span className="flex items-center gap-1">
          <Button variant="ghost" size="icon" aria-pressed={muted} aria-label={muted ? t("Unmute") : t("Mute")} onClick={() => { if (audio.current) audio.current.muted = !muted; }}>{muted || !volume ? <VolumeX /> : <Volume2 />}</Button>
          <input type="range" aria-label={t("Volume")} aria-valuetext={`${Math.round(volume * 100)}%`} className="h-2 w-20 accent-(--primary)" min={0} max={1} step={0.05} value={muted ? 0 : volume}
            onChange={(e) => { const v = Number(e.target.value); setVolume(v); setMuted(false); if (audio.current) { audio.current.muted = false; audio.current.volume = v; } }} />
        </span>
        </span>
      </div>
      <Waveform audio={audio} playing={playing} aligned={Boolean(track) && flags.length > 0} heights={heights} state={heights ? "ready" : shape.data || shape.error ? "none" : "loading"} flags={flags} now={now * 1000} length={length * 1000}>
        <input type="range" aria-label={t("Position in the recording")} aria-valuetext={`${position(now * 1000)} / ${position(length * 1000)}`} className="absolute inset-0 size-full cursor-pointer opacity-0" min={0} max={length || 1} step={0.1} value={Math.min(now, length || 1)}
          onChange={(e) => moveTo(Number(e.target.value))} />
      </Waveform>
      {track?.(now * 1000, length ? length * 1000 : null)}
      {error && <ErrorNote error={error} retry={() => { setError(null); setWaiting(false); audio.current?.load(); }} />}
    </div>
  );
}
