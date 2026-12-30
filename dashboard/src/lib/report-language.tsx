"use client";
import { createContext, useCallback, useContext, useEffect, useEffectEvent, useMemo, useRef, useState } from "react";
import { recordings } from "@/lib/api/endpoints";
import type { ApiError } from "@/lib/api/client";
import type { ReportTranslation } from "@/lib/i18n";
import { useWords } from "@/lib/language";
import { useLoad } from "@/lib/use-load";

const nothing = () => {};
interface Translated { found: ReportTranslation | null; error: ApiError | null; loading: boolean; slow: boolean; again: () => void }
const TranslatedContext = createContext<Translated>({ found: null, error: null, loading: false, slow: false, again: nothing });
export const useTranslated = () => useContext(TranslatedContext);
const POLL_MS = 2_000, SLOW_AFTER = 45, SLOW_POLL_MS = 10_000;

/** The AI's text about one call in the officer's language. Nothing is fetched in English. In another language it is
 *  asked for once, and only what has no translation is translated. The report is not loaded again and nothing is analysed. `version` changes with the report. */
export function CallTranslation({ callId, version, onReady, children }: { callId: string; version: string | null; /** A translation that was waited for has ended. */ onReady?: () => void; children: React.ReactNode }) {
  const { lang } = useWords();
  const [slow, setSlow] = useState(false);
  const { data, error, loading, reload } = useLoad<ReportTranslation & { of: string | null }>(lang !== "en" && version !== null ? `words:${lang}:${callId}` : null, async (signal) => {
    const found = await recordings.translation(callId, lang, true, signal);
    if (found.state !== "missing") return { ...found, of: version };
    await recordings.translate(callId, lang);
    return { ...found, state: "waiting", of: version };
  });
  const seen = useRef(version);
  useEffect(() => {
    if (seen.current !== version && seen.current !== null) reload(); // the report has other words now
    seen.current = version;
  }, [version, reload]);
  const old = data !== null && !error && data.of !== version; // it is about the words before
  const waiting = lang !== "en" && data?.state === "waiting";
  const ended = useEffectEvent(() => { setSlow(false); reload(); onReady?.(); });
  useEffect(() => {
    if (!waiting) return;
    let timer: ReturnType<typeof setTimeout>, count = 0, over = false;
    const look = async () => {
      const now = await recordings.translation(callId, lang, false).catch(() => null);
      if (over) return;
      if (now && now.state !== "waiting") { ended(); return; }
      if (++count === SLOW_AFTER) setSlow(true);
      timer = setTimeout(look, count < SLOW_AFTER ? POLL_MS : SLOW_POLL_MS);
    };
    timer = setTimeout(look, POLL_MS);
    return () => { over = true; clearTimeout(timer); };
  }, [waiting, callId, lang, data]);
  const again = useCallback(() => { void recordings.translate(callId, lang).catch(() => null).then(reload); }, [callId, lang, reload]);
  const value = useMemo(() => ({ found: lang !== "en" ? data : null, error, loading: lang !== "en" && (loading || old), slow, again }), [lang, data, error, loading, old, slow, again]);
  return <TranslatedContext.Provider value={value}>{children}</TranslatedContext.Provider>;
}
