// The shape of a recording, drawn from its own sound, and which parts of it the AI flagged.
import { SEVERITIES, type Severity } from "@/lib/api/types";

/** A part of the call with words that the AI flagged, in milliseconds. */
export interface Flag { ms: number; endMs: number; severity: Severity; category: string; quote?: string }
export interface Bar { index: number; height: number; severity: Severity | null; at: number }

const PER_SECOND = 50; // heights read from the sound; the picture has fewer bars
const RATE = 8_000; // enough for a picture, and long calls stay small in memory
const MOST_BYTES = 150_000_000; // a larger file is played, but not drawn

/** The loudest moment of each part, from 0 to 1. The loudest of the recording is 1, so a quiet one can be read too. */
export function peaks(channels: ArrayLike<number>[], count: number): number[] {
  const samples = channels[0]?.length ?? 0;
  const found = Array.from({ length: count }, (_, i) => {
    const from = Math.floor((i * samples) / count), to = Math.min(samples, Math.max(from + 1, Math.floor(((i + 1) * samples) / count)));
    let top = 0;
    for (const c of channels) for (let k = from; k < to; k++) top = Math.max(top, Math.abs(c[k]!));
    return top;
  });
  const most = found.reduce((a, b) => Math.max(a, b), 0);
  return most > 0 ? found.map((x) => x / most) : found;
}

/** `count` bars from the heights of a recording. Each is the average of its part, so that a long call
 *  keeps its louder and quieter stretches. The tallest is 1. */
export function shape(heights: number[], count: number): number[] {
  const found = Array.from({ length: count }, (_, i) => {
    const from = Math.floor((i * heights.length) / count), to = Math.max(from + 1, Math.floor(((i + 1) * heights.length) / count));
    const part = heights.slice(from, to);
    return part.length ? part.reduce((a, b) => a + b, 0) / part.length : 0;
  });
  const most = Math.max(...found);
  return most > 0 ? found.map((x) => x / most) : found;
}

/** The colour at `share` (0 to 1) of the way through these #rrggbb colours. */
export function blend(colours: string[], share: number): string {
  const at = Math.min(1, Math.max(0, share)) * (colours.length - 1), i = Math.min(colours.length - 2, Math.floor(at));
  const part = (c: string, k: number) => parseInt(c.slice(1 + 2 * k, 3 + 2 * k), 16);
  return `rgb(${[0, 1, 2].map((k) => Math.round(part(colours[i]!, k) + (part(colours[i + 1]!, k) - part(colours[i]!, k)) * (at - i))).join(", ")})`;
}

/** The most severe of the flagged parts that touch this stretch, however short they are. */
export function flagIn(flags: Flag[], fromMs: number, toMs: number): Flag | null {
  let worst: Flag | null = null;
  for (const f of flags) {
    if (f.ms < toMs && Math.max(f.endMs, f.ms + 1) > fromMs && (!worst || SEVERITIES.indexOf(f.severity) < SEVERITIES.indexOf(worst.severity))) worst = f;
  }
  return worst;
}
export const flagAt = (flags: Flag[], ms: number) => flagIn(flags, ms, ms + 1);

/** `at` is the middle of a bar, in milliseconds. */
export function bars(heights: number[], flags: Flag[], lengthMs: number): Bar[] {
  const wide = lengthMs / heights.length;
  return heights.map((height, index) => ({ index, height, at: (index + 0.5) * wide, severity: lengthMs > 0 ? flagIn(flags, index * wide, (index + 1) * wide)?.severity ?? null : null }));
}

/** PER_SECOND heights for each second. Null when the browser cannot read the sound, or the file is too large to read as a whole. */
export async function readPeaks(sound: Response): Promise<number[] | null> {
  if (Number(sound.headers.get("content-length") ?? 0) > MOST_BYTES) { await sound.body?.cancel(); return null; }
  const data = await sound.arrayBuffer();
  try {
    const read = await new OfflineAudioContext(1, 1, RATE).decodeAudioData(data);
    return peaks(Array.from({ length: read.numberOfChannels }, (_, i) => read.getChannelData(i)), Math.max(1, Math.round(read.duration * PER_SECOND)));
  } catch { return null; }
}
