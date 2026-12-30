import { describe, expect, it } from "vitest";
import type { Severity } from "@/lib/api/types";
import { bars, blend, flagAt, peaks, shape, type Flag } from "@/lib/waveform";

const flag = (ms: number, endMs: number, severity: Severity = "high"): Flag => ({ ms, endMs, severity, category: "threat" });
describe("the waveform", () => {
  it("shows the loudest moment of each part, on any side, beside the loudest of all", () => {
    expect(peaks([new Float32Array([0, 0.125, -0.25, 0]), new Float32Array([0, 0, 0, 0.5])], 2)).toEqual([0.25, 1]);
    expect(peaks([new Float32Array(4)], 2)).toEqual([0, 0]); // silence is flat, not an error
    expect(peaks([], 2)).toEqual([0, 0]);
    expect(peaks([[0.5, 1]], 4)).toEqual([0.5, 0.5, 1, 1]); // a short call has fewer samples than bars
    expect(peaks([new Float32Array(300_000).fill(0.1)], 200_000)).toHaveLength(200_000); // hours long
  });
  it("draws any recording with the bars there is room for", () => {
    expect(shape([0, 0.5, 1, 1], 2)).toEqual([0.25, 1]); // the average, not the loudest
    expect(shape([0.25, 0.5], 4)).toEqual([0.5, 0.5, 1, 1]); // a very short call
    expect(shape([], 3)).toEqual([0, 0, 0]);
    expect(shape([0, 0], 1)).toEqual([0]);
  });
  it("runs through its colours from one end to the other", () => {
    expect([0, 0.25, 0.5, 1, 2].map((x) => blend(["#000000", "#6400c8", "#ffffff"], x))).toEqual(["rgb(0, 0, 0)", "rgb(50, 0, 100)", "rgb(100, 0, 200)", "rgb(255, 255, 255)", "rgb(255, 255, 255)"]);
  });
  it("gives each bar that a flagged part touches its severity, and no other", () => {
    const marked = (flags: Flag[]) => bars([1, 1, 1, 1], flags, 4000).map((b) => b.severity);
    expect(marked([flag(1000, 2500)])).toEqual([null, "high", "high", null]);
    expect(marked([flag(3200, 3200, "low")])).toEqual([null, null, null, "low"]); // very short, still seen
    expect(marked([flag(0, 4000, "low"), flag(1000, 2000, "critical"), flag(0, 3000, "medium")])).toEqual(["medium", "critical", "medium", "low"]);
    expect(marked([])).toEqual([null, null, null, null]);
    expect(bars([1, 1], [flag(0, 9)], 0).some((b) => b.severity)).toBe(false); // the length is not known yet
  });
  it("knows what is said now, the most severe first", () => {
    const flags = [flag(1000, 2000, "medium"), flag(1500, 3000, "critical")];
    expect([999, 1000, 1499, 1500, 2999, 3000].map((ms) => flagAt(flags, ms)?.severity ?? null)).toEqual([null, "medium", "medium", "critical", "critical", null]);
  });
});
