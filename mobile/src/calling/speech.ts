import * as Speech from "expo-speech";
import { useCallback, useEffect, useState } from "react";

const START_MS = 4_000; // no sound by then: this device cannot read aloud
const LONGEST_MS = 45_000;

/** Reads text aloud. `heard` is true once it was read to the end, or cannot be read here. */
export function useSpoken(text: string, language: string) {
  const [heard, setHeard] = useState(false);
  const [silent, setSilent] = useState(false);
  const [turn, setTurn] = useState(0);
  useEffect(() => {
    let current = true;
    let begun = false;
    const done = () => { if (current) setHeard(true); };
    const failed = () => { if (current) { setSilent(true); setHeard(true); } };
    Speech.speak(text, { language, rate: 0.9, onStart: () => { begun = true; if (current) setSilent(false); }, onDone: done, onError: failed });
    const first = setTimeout(() => { if (!begun) failed(); }, START_MS);
    const last = setTimeout(done, LONGEST_MS);
    return () => { current = false; clearTimeout(first); clearTimeout(last); void Speech.stop(); };
  }, [text, language, turn]);
  return { heard, silent, again: useCallback(() => setTurn((t) => t + 1), []) };
}
export function say(text: string, language: string) {
  void Speech.stop();
  Speech.speak(text, { language, rate: 0.9 });
}
