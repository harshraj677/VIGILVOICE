"use client";
import { createContext, useCallback, useContext, useEffect, useEffectEvent, useMemo, useRef, useState } from "react";
import { recordings } from "@/lib/api/endpoints";
import type { ApiError } from "@/lib/api/client";
import { label, phrase, type Lang, type Phrase, type ReportKannada, type Values } from "@/lib/i18n";
import { useOfficer } from "@/lib/session";
import { useLoad } from "@/lib/use-load";

interface Words {
  lang: Lang; setLang: (l: Lang) => void;
  /** Also the English that a Kannada text was made from. Paper always has both. */ both: boolean; setBoth: (b: boolean) => void;
  /** A phrase of the screen. */ t: (p: Phrase, values?: Values) => string;
  /** A label from a list, such as a category or a status. */ l: (english: string) => string;
}
const nothing = () => {};
const wordsIn = (lang: Lang) => ({ t: (p: Phrase, v?: Values) => phrase(lang, p, v), l: (e: string) => label(lang, e) });
const WordsContext = createContext<Words>({ lang: "en", setLang: nothing, both: false, setBoth: nothing, ...wordsIn("en") });
/** English everywhere but inside <ReportLanguage>. */
export const useWords = () => useContext(WordsContext);

/** The language that an officer reads reports in. Kept in this browser for the next visit. */
export function ReportLanguage({ children }: { children: React.ReactNode }) {
  const key = `vigilvoice.report-language.${useOfficer().staffNo}`;
  const [lang, setState] = useState<Lang>(() => { try { return localStorage.getItem(key) === "kn" ? "kn" : "en"; } catch { return "en"; } });
  const [both, setBoth] = useState(false);
  const value = useMemo<Words>(() => ({
    lang, both, setBoth, ...wordsIn(lang),
    setLang: (next) => { setState(next); try { localStorage.setItem(key, next); } catch { /* it then lasts for this page */ } },
  }), [lang, both, key]);
  return <WordsContext.Provider value={value}>{children}</WordsContext.Provider>;
}

interface Translated { kannada: ReportKannada | null; error: ApiError | null; loading: boolean; slow: boolean; again: () => void }
const TranslatedContext = createContext<Translated>({ kannada: null, error: null, loading: false, slow: false, again: nothing });
export const useTranslated = () => useContext(TranslatedContext);
const POLL_MS = 2_000, SLOW_AFTER = 45, SLOW_POLL_MS = 10_000;

/** The Kannada of one call. Nothing is fetched in English. In Kannada it is asked for once, and only what has
 *  none is translated. The report is not loaded again and nothing is analysed. `version` changes with the report. */
export function CallTranslation({ callId, version, onReady, children }: { callId: string; version: string | null; /** A translation that was waited for has ended. */ onReady?: () => void; children: React.ReactNode }) {
  const { lang } = useWords();
  const [slow, setSlow] = useState(false);
  const { data, error, loading, reload } = useLoad<ReportKannada & { of: string | null }>(lang === "kn" && version !== null ? `kannada:${callId}` : null, async (signal) => {
    const found = await recordings.kannada(callId, true, signal);
    if (found.state !== "missing") return { ...found, of: version };
    await recordings.translate(callId);
    return { ...found, state: "waiting", of: version };
  });
  const seen = useRef(version);
  useEffect(() => {
    if (seen.current !== version && seen.current !== null) reload(); // the report has other words now
    seen.current = version;
  }, [version, reload]);
  const old = data !== null && !error && data.of !== version; // it is about the words before
  const waiting = lang === "kn" && data?.state === "waiting";
  const ended = useEffectEvent(() => { setSlow(false); reload(); onReady?.(); });
  useEffect(() => {
    if (!waiting) return;
    let timer: ReturnType<typeof setTimeout>, count = 0, over = false;
    const look = async () => {
      const now = await recordings.kannada(callId, false).catch(() => null);
      if (over) return;
      if (now && now.state !== "waiting") { ended(); return; }
      if (++count === SLOW_AFTER) setSlow(true);
      timer = setTimeout(look, count < SLOW_AFTER ? POLL_MS : SLOW_POLL_MS);
    };
    timer = setTimeout(look, POLL_MS);
    return () => { over = true; clearTimeout(timer); };
  }, [waiting, callId, data]);
  const again = useCallback(() => { void recordings.translate(callId).catch(() => null).then(reload); }, [callId, reload]);
  const value = useMemo(() => ({ kannada: lang === "kn" ? data : null, error, loading: lang === "kn" && (loading || old), slow, again }), [lang, data, error, loading, old, slow, again]);
  return <TranslatedContext.Provider value={value}>{children}</TranslatedContext.Provider>;
}
