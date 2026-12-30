"use client";
import { useEffect, useRef } from "react";
import { SEVERITIES, type Severity } from "@/lib/api/types";
import { useWords } from "@/lib/language";
import { cn } from "@/lib/utils";
import { bars, blend, flagAt, shape, type Flag } from "@/lib/waveform";

const STEP = 7, WIDE = 3.5; // pixels from bar to bar, and of a bar
const EDGE = 8; // the slider's knob is 16 px wide, so its middle moves between 8 px from each end: the bars do too
const NEAR = 60; // pixels around the line where the bars swell while it plays
const LEAST = 12; // silence is a short bar
const CALM = ["--wave-1", "--wave-2", "--wave-3", "--wave-4"];

/** The whole call in one picture, with a line where the sound is now. Its colours run from magenta to blue,
 *  which no severity has; flagged words are in the colour of theirs. `children` is the slider that lies over it. */
export function Waveform({ audio, heights, flags, now, length, playing, aligned, state, children }: {
  audio: React.RefObject<HTMLAudioElement | null>;
  /** Null while there is no shape: then it is a flat line, still with its coloured parts. */ heights: number[] | null;
  flags: Flag[]; now: number; length: number; playing: boolean;
  /** In the columns of the evidence timeline below it. */ aligned: boolean; state: "loading" | "ready" | "none"; children: React.ReactNode;
}) {
  const { t } = useWords();
  const canvas = useRef<HTMLCanvasElement>(null);
  const still = playing ? 0 : now; // while it plays, each frame asks the sound itself for the time
  useEffect(() => {
    const c = canvas.current, g = c?.getContext("2d");
    if (!c || !g) return;
    const css = getComputedStyle(c), colour = (name: string) => css.getPropertyValue(name).trim();
    const risk = Object.fromEntries(SEVERITIES.map((s) => [s, colour(`--risk-${s}`)])) as Record<Severity, string>;
    const calm = CALM.map(colour), line = colour("--foreground");
    const moves = playing && !matchMedia("(prefers-reduced-motion: reduce)").matches;
    let list = bars([], flags, length), w = 0, h = 0;
    const draw = (clock: number) => {
      g.clearRect(0, 0, w, h);
      const ms = playing && audio.current ? audio.current.currentTime * 1000 : still;
      const x = (at: number) => EDGE + (length ? Math.min(1, at / length) : 0) * (w - 2 * EDGE), here = x(ms);
      if (length) for (const f of flags) {
        g.globalAlpha = 0.18; g.fillStyle = risk[f.severity];
        g.fillRect(x(f.ms), 0, Math.max(2, x(f.endMs) - x(f.ms)), h);
      }
      g.globalAlpha = 1;
      for (const b of list) {
        const middle = EDGE + ((b.index + 0.5) * (w - 2 * EDGE)) / list.length;
        const swell = moves ? 1 + 0.3 * Math.exp(-(((middle - here) / NEAR) ** 2)) * Math.sin(clock / 90 + b.index * 0.9) : 1;
        const tall = Math.min(h - 8, Math.max(LEAST, b.height * (h - 24) * swell));
        g.fillStyle = b.severity ? risk[b.severity] : blend(calm, (b.index + 0.5) / list.length);
        g.fillRect(middle - WIDE / 2, (h - tall) / 2, WIDE, tall);
      }
      g.fillStyle = line;
      g.fillRect(here - 1, 0, 2, h);
      g.beginPath(); g.arc(here, 4, 4, 0, 7); g.arc(here, h - 4, 4, 0, 7); g.fill();
    };
    const fit = () => {
      const dots = devicePixelRatio || 1;
      w = c.clientWidth; h = c.clientHeight;
      c.width = Math.round(w * dots); c.height = Math.round(h * dots);
      g.setTransform(dots, 0, 0, dots, 0, 0);
      list = bars(shape(heights ?? [], Math.max(1, Math.floor((w - 2 * EDGE) / STEP))), flags, length);
      draw(0);
    };
    let frame = 0;
    const next = (clock: number) => { draw(clock); frame = requestAnimationFrame(next); };
    const size = new ResizeObserver(fit); // it calls once at the start too
    size.observe(c);
    if (playing) frame = requestAnimationFrame(next);
    return () => { cancelAnimationFrame(frame); size.disconnect(); };
  }, [audio, heights, flags, length, playing, still]);
  return (
    <div className={cn("grid items-center gap-x-3 gap-y-1", aligned && "sm:grid-cols-[9rem_minmax(0,1fr)]")}>
      {aligned && <span className="text-sm">{t("Whole call")}</span>}
      <div data-waveform={state} className="relative h-32 overflow-hidden rounded-lg border bg-linear-to-r from-wave-from to-wave-to has-focus-visible:border-ring has-focus-visible:ring-3 has-focus-visible:ring-ring/50">
        <canvas ref={canvas} aria-hidden data-wave={flagAt(flags, now)?.severity ?? "calm"} className="block size-full" />
        {children}
      </div>
      {state !== "ready" && <p role="status" className={cn("text-xs text-muted-foreground", aligned && "sm:col-start-2")}>{t(state === "loading" ? "Drawing the waveform…" : "The waveform of this recording cannot be shown. It can still be played.")}</p>}
    </div>
  );
}
