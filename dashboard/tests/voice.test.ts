import { describe, expect, it } from "vitest";
import type { VoiceLine } from "@/lib/api/types";
import { voiceLanes, worthHearing } from "@/lib/voice";

const line = (id: number, emotion: VoiceLine["emotion"], start: number, end: number, more: Partial<VoiceLine> = {}): VoiceLine =>
  ({ segment_id: String(id), speaker_id: null, start_time: start, end_time: end, emotion, unsure: emotion ? null : "mixed", confidence: 0.8, scores: {}, flagged: false, ...more });

describe("how the voices sounded", () => {
  it("gives each emotion one lane, the strained ones first, with its share of the talk", () => {
    const { lanes, untold } = voiceLanes([line(1, "calm", 0, 5), line(2, "anger", 5, 7), line(3, null, 7, 10)], 20_000);
    expect(lanes.map((x) => [x.emotion, x.share])).toEqual([["anger", 20], ["calm", 50]]);
    expect(untold).toBe(30);
    expect(lanes[0]!.spots).toEqual([{ id: "2", ms: 5000, endMs: 7000, left: 25, width: 10 }]);
  });
  it("stays inside the bar when a line ends after the recording, and when the length is not known", () => {
    for (const length of [0, 4000]) {
      const [spot] = voiceLanes([line(1, "fear", 5, 10)], length).lanes[0]!.spots;
      expect(spot!.left + spot!.width).toBeLessThanOrEqual(100);
    }
    expect(voiceLanes([], 0)).toEqual({ lanes: [], untold: 0 });
  });
  it("lists strained lines that no finding quotes: the surest eight, in order of time", () => {
    const many = Array.from({ length: 12 }, (_, i) => line(i, "anger", i, i + 1, { confidence: i / 12 }));
    expect(worthHearing(many).map((v) => v.segment_id)).toEqual(["4", "5", "6", "7", "8", "9", "10", "11"]);
    expect(worthHearing([line(1, "anger", 0, 1, { flagged: true }), line(2, "happiness", 1, 2), line(3, null, 2, 3)])).toEqual([]);
  });
});
