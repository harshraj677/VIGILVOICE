// How the voices sounded, put in order for the call page. None of this changes a finding or its severity.
import type { Emotion, VoiceLine } from "@/lib/api/types";

/** Voices worth an officer's ear, first; then the rest. */
export const STRAINED: readonly Emotion[] = ["anger", "fear", "distress", "sadness", "disgust"];
const ORDER: readonly Emotion[] = [...STRAINED, "surprise", "happiness", "calm"];
const MOST = 8;

export interface VoiceSpot { id: string; ms: number; endMs: number; left: number; width: number }
export interface VoiceLane { emotion: Emotion; share: number; spots: VoiceSpot[] }

/** One lane for each emotion heard. `share` is its part of the time that anyone talked, in whole percent; `left` and `width`
 *  are percentages of the call. `untold` is the share in which none could be told. */
export function voiceLanes(lines: VoiceLine[], lengthMs: number): { lanes: VoiceLane[]; untold: number } {
  const time = (list: VoiceLine[]) => list.reduce((sum, v) => sum + Math.max(0, v.end_time - v.start_time), 0);
  const all = time(lines), end = Math.max(lengthMs, ...lines.map((v) => v.end_time * 1000));
  const share = (list: VoiceLine[]) => (all > 0 ? Math.round((time(list) * 100) / all) : 0);
  const lanes = ORDER.flatMap((emotion) => {
    const mine = lines.filter((v) => v.emotion === emotion);
    return mine.length ? [{ emotion, share: share(mine), spots: mine.map((v) => ({ id: v.segment_id, ms: v.start_time * 1000, endMs: v.end_time * 1000, left: (v.start_time * 100_000) / end, width: ((v.end_time - v.start_time) * 100_000) / end })) }] : [];
  });
  return { lanes, untold: share(lines.filter((v) => !v.emotion)) };
}

/** Lines with a strained voice that no finding quotes: the surest few, in the order they were said. */
export const worthHearing = (lines: VoiceLine[]): VoiceLine[] => lines.filter((v) => v.emotion && STRAINED.includes(v.emotion) && !v.flagged)
  .sort((a, b) => b.confidence - a.confidence).slice(0, MOST).sort((a, b) => a.start_time - b.start_time);
