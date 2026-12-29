"use client";
import { createContext, Fragment, useContext, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { isLang, label, phrase, plain, say, type Lang, type Phrase, type Values } from "@/lib/i18n";
import { useSession } from "@/lib/session";

interface Words {
  lang: Lang; setLang: (l: Lang) => void;
  /** Also the English that a translation of the AI's text was made from. */ both: boolean; setBoth: (b: boolean) => void;
  /** A phrase of the screen. */ t: (p: Phrase, values?: Values) => string;
  /** One or many: the phrase for this number, with {n} filled in. */ tn: (n: number, one: Phrase, many: Phrase) => string;
  /** A label from a list, such as a category or a status. */ l: (english: string) => string;
}
const wordsIn = (lang: Lang) => ({
  t: (p: Phrase, v?: Values) => phrase(lang, p, v), l: (e: string) => label(lang, e),
  tn: (n: number, one: Phrase, many: Phrase) => phrase(lang, n === 1 ? one : many, { n }),
});
const Context = createContext<Words>({ lang: "en", setLang: () => {}, both: false, setBoth: () => {}, ...wordsIn("en") });
export const useWords = () => useContext(Context);

// Kept in this browser for each officer, and for the sign-in page, which does not know who comes.
const KEY = "vigilvoice.language";
const listeners = new Set<() => void>();
let chosen: Lang | null = null; // at the sign-in page, or when the browser keeps nothing
const read = (key: string) => { try { return localStorage.getItem(key); } catch { return null; } };
const write = (key: string, l: Lang) => { try { localStorage.setItem(key, l); } catch { chosen = l; } };
function current(staffNo: string | null): Lang {
  const found = chosen ?? (staffNo && (read(`${KEY}.${staffNo}`) ?? read(`vigilvoice.report-language.${staffNo}`))) ?? read(KEY);
  return isLang(found) ? found : "en";
}
function subscribe(fn: () => void) {
  listeners.add(fn);
  window.addEventListener("storage", fn);
  return () => { listeners.delete(fn); window.removeEventListener("storage", fn); };
}

/** The language of the whole dashboard. Changing it loads no page and loses nothing that was typed. */
export function LanguageProvider({ children }: { children: React.ReactNode }) {
  const { state } = useSession();
  const staffNo = state.phase === "signed_in" ? state.officer.staffNo : null;
  const lang = useSyncExternalStore<Lang>(subscribe, () => current(staffNo), () => "en");
  const [both, setBoth] = useState(false);
  useEffect(() => { document.documentElement.lang = lang; }, [lang]);
  useEffect(() => {
    if (!staffNo || !chosen) return; // what was chosen to sign in with stays
    const l = chosen;
    chosen = null;
    write(`${KEY}.${staffNo}`, l);
  }, [staffNo]);
  const value = useMemo<Words>(() => ({
    lang, both, setBoth, ...wordsIn(lang),
    setLang: (next) => {
      chosen = staffNo ? null : next;
      write(KEY, next);
      if (staffNo) write(`${KEY}.${staffNo}`, next);
      listeners.forEach((fn) => fn());
    },
  }), [lang, both, staffNo]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

/** A phrase with something other than text in it, such as a link. */
export function T({ p, v }: { p: Phrase; v: Record<string, React.ReactNode> }) {
  const { lang } = useWords();
  return plain(lang, p).split(/(\{\w+\})/).map((x, i) => <Fragment key={i}>{/^\{\w+\}$/.test(x) ? v[x.slice(1, -1)] : x}</Fragment>);
}
/** What the backend says. A message without a translation is shown in English, and said to be. */
export function Said({ children: text }: { children: string }) {
  const { lang, t } = useWords();
  return say(lang, text) ?? <>{t("The service answered in English:")} <span lang="en">{text}</span></>;
}
