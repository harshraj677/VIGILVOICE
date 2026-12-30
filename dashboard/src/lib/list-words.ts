"use client";
import { useEffect, useEffectEvent, useSyncExternalStore } from "react";
import { recordings } from "@/lib/api/endpoints";
import type { Alert } from "@/lib/api/types";
import { readable, type Lang, type Phrase } from "@/lib/i18n";
import { useWords } from "@/lib/language";
import { useOfficer } from "@/lib/session";

// The AI's words in a list or a banner, in the officer's language. A list asks for what it shows and has no
// translation, by itself: once for each call, a few at a time, in the order of the list. The backend keeps each
// translation, puts finding threats first and has a daily limit; when the service gives none, no more is asked for.
type Listed = Pick<Alert, "callId" | "preview">;
type State = "asked" | "ready" | "none";
const AT_ONCE = 4, LOOK_MS = 2_000, SLOW_LOOK_MS = 10_000, SLOW_AFTER = 45;
const states = new Map<string, State>();
// All the rows of a call wait for the same request, so they change together.
const queue: { call: string; callId: string; lang: Lang; keys: string[] }[] = [];
const going = new Map<string, string[]>();
const listeners = new Set<() => void>();
let running = 0;
const tell = () => listeners.forEach((fn) => fn());
const subscribe = (fn: () => void) => { listeners.add(fn); return () => { listeners.delete(fn); }; };
const pause = (ms: number) => new Promise((done) => setTimeout(done, ms));

/** Whether a row still has English words that this officer cannot read in their language. */
export const lacks = (lang: Lang, p: Alert["preview"]): boolean => lang !== "en" && Boolean(p)
  && (!p!.explanationLocalized || p!.words.some((w) => !w.localized && !readable(lang, w.quote, w.language)));
// Other words of the same call are another question.
const keyOf = (staffNo: string, lang: Lang, a: Listed) => JSON.stringify([staffNo, lang, a.callId, a.preview?.explanation, a.preview?.words.length]);

async function translate(callId: string, lang: Lang): Promise<State> {
  let found = await recordings.translation(callId, lang, false);
  if (found.state === "missing") found = await recordings.translate(callId, lang);
  for (let looks = 1; found.state === "waiting"; looks++) {
    await pause(looks < SLOW_AFTER ? LOOK_MS : SLOW_LOOK_MS);
    found = await recordings.translation(callId, lang, false);
  }
  return found.state === "ready" ? "ready" : "none";
}
function next() {
  while (running < AT_ONCE && queue.length) {
    const { call, callId, lang, keys } = queue.shift()!;
    running += 1;
    void translate(callId, lang).catch((): State => "none").then((s) => {
      running -= 1;
      going.delete(call);
      for (const key of keys) states.set(key, s);
      tell();
      next();
    });
  }
}

/** Gets the translations of these rows and reads the list again when one has come. */
export function useListWords(rows: readonly Listed[] | null | undefined, reload: () => void) {
  const { lang } = useWords();
  const { staffNo } = useOfficer();
  const missing = (rows ?? []).filter((a) => lacks(lang, a.preview));
  const keys = missing.map((a) => keyOf(staffNo, lang, a)).join("\n");
  const start = useEffectEvent(() => {
    for (const a of missing) {
      const key = keyOf(staffNo, lang, a);
      if (states.has(key)) continue;
      states.set(key, "asked");
      const call = JSON.stringify([staffNo, lang, a.callId]);
      const keys = going.get(call) ?? [];
      keys.push(key);
      if (keys.length > 1) continue;
      going.set(call, keys);
      queue.push({ call, callId: a.callId, lang, keys });
    }
    tell();
    next();
  });
  useEffect(() => { if (keys) start(); }, [keys]);
  // How many of them have ended: each one that ends is worth another look at the list.
  const ended = useSyncExternalStore(subscribe, () => (keys ? keys.split("\n").filter((k) => states.has(k) && states.get(k) !== "asked").length : 0), () => 0);
  const again = useEffectEvent(reload);
  useEffect(() => { if (ended) again(); }, [ended]);
}
/** What to say beside a text that is still in English. */
export function useWordsState(a: Listed): Phrase {
  const { lang } = useWords();
  const { staffNo } = useOfficer();
  const key = keyOf(staffNo, lang, a);
  const state = useSyncExternalStore(subscribe, () => states.get(key), () => undefined);
  return state === "asked" || state === "ready" ? "Being translated" : state === "none" ? "Translation unavailable" : "Not translated yet";
}
