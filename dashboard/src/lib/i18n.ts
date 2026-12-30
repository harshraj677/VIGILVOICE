// The languages of the dashboard. English stays in the components and is the key to the others, so
// the type of `t` refuses a phrase that has no translation in phrases.ts.
import { PHRASES } from "@/lib/phrases";

export type Lang = "en" | "kn" | "hi";
/** Each by its own name, as someone who reads only that language looks for it. */
export const LANGS: readonly (readonly [Lang, string])[] = [["en", "English"], ["kn", "ಕನ್ನಡ"], ["hi", "हिन्दी"]];
export const isLang = (x: unknown): x is Lang => LANGS.some(([l]) => l === x);

export type Phrase = Extract<keyof typeof PHRASES, string>;
export type Values = Record<string, string | number>;

const known = (text: string): text is Phrase => Object.hasOwn(PHRASES, text);
/** A phrase before its values are put in. What follows a "|" tells two meanings of one English word apart. */
export const plain = (lang: Lang, p: Phrase): string => (lang === "en" ? p.split("|")[0]! : PHRASES[p][lang === "kn" ? 0 : 1]);
const fill = (text: string, values?: Values) => (values ? text.replace(/\{(\w+)\}/g, (all, k: string) => String(values[k] ?? all)) : text);
export const phrase = (lang: Lang, p: Phrase, values?: Values) => fill(plain(lang, p), values);
/** A label that comes from a list or a code, such as a category. tests/i18n.test.ts checks that each is translated. */
export const label = (lang: Lang, english: string) => (known(english) ? plain(lang, english) : english);

// What the backend writes with a number or a state in it.
const TEMPLATES: readonly Phrase[] = [
  "This alert is {state}. Refresh and try again.", "An incident cannot go from {state} to {next}.", "An incident holds at most {n} alerts.",
  "More than {n} alerts. Choose a shorter period.", "{n} waiting.", "{n} overdue.", "{n} failed in the last 5 minutes.",
  "{n} sessions failed in the last 5 minutes.", "Answered in {n} ms.", "{n} sending heartbeats.", "Google refused the API key ({n}). Check {setting}, then start the worker again.",
  "Google refused the API key. Check {setting}, then start the worker again.", "Transcription of recordings is not set up. Set {setting} and {other}, then start the worker again.",
  "Sarvam refused the API key. Check {setting}, then start the worker again.", "Every monitored call is recorded to disk ({setting}).",
];
const escaped = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
// {setting} stands for the name of a setting, which no screen may hold itself (test_m08_config.py).
// {n} is a number and nothing else, so that "None waiting." is not one of them.
const MATCH = TEMPLATES.map((p) => [p, new RegExp(`^${p.split(/(\{\w+\})/).map((x) => (x === "{n}" ? "(\\d+)" : /^\{\w+\}$/.test(x) ? "([^.]+?)" : escaped(x))).join("")}$`), [...p.matchAll(/\{(\w+)\}/g)].map((m) => m[1]!)] as const);
function sentence(lang: Lang, text: string): string | null {
  if (known(text)) return plain(lang, text);
  for (const [p, pattern, names] of MATCH) {
    const m = pattern.exec(text);
    if (m) return phrase(lang, p, Object.fromEntries(names.map((n, i) => { const v = m[i + 1]!; return [n, /^[\dA-Z_]+$/.test(v) ? v : label(lang, v.charAt(0).toUpperCase() + v.slice(1))]; })));
  }
  return null;
}
/** A message of the backend in the officer's language, or null when it is not one we know. */
export function say(lang: Lang, text: string): string | null {
  if (lang === "en") return text;
  const parts = text.split(/(?<=\.)\s+(?=[A-Z0-9])/);
  const said: string[] = [];
  for (let from = 0, to = parts.length; from < parts.length; to = parts.length) { // the longest that is known, then the rest
    let found: string | null = null;
    for (; to > from && !found; to -= found ? 0 : 1) found = sentence(lang, parts.slice(from, to).join(" "));
    if (!found) return null;
    said.push(found);
    from = to;
  }
  return said.join(" ");
}

const SCRIPT: Record<Exclude<Lang, "en">, RegExp> = { kn: /[\u0c80-\u0cff]/, hi: /[\u0900-\u097f]/ };
/** Words said in the officer's language and written in its letters need no translation. The same rule as the backend's. */
export function readable(lang: Lang, text: string, spoken?: string | null): boolean {
  if (lang === "en") return true;
  const letters = text.match(/[\p{L}\p{M}]/gu) ?? [];
  const own = letters.filter((c) => SCRIPT[lang].test(c)).length * 2 > letters.length || !letters.length;
  return own && (lang === "kn" || !letters.length || !spoken || spoken.toLowerCase().startsWith("hi")); // Marathi and Nepali use the same letters
}

/** The answer of /report/translation: the translation by the exact English words, and quotes by their place. */
export interface Translated { text: string; uncertain: boolean; fixed?: boolean }
export interface ReportTranslation {
  state: "ready" | "waiting" | "missing" | "partial" | "unavailable"; reason: string | null; not_translated: number;
  texts: Record<string, Translated>; quotes: { segment_id: string; start: number; end: number; text: string; uncertain: boolean }[];
}
export const textIn = (k: ReportTranslation | null, english: string): Translated | null =>
  (k && Object.hasOwn(k.texts, english) ? k.texts[english]! : null);
export const quoteIn = (k: ReportTranslation | null, segmentId: string, mark: { start: number; end: number } | null | undefined): Translated | null =>
  k?.quotes.find((q) => mark && q.segment_id === segmentId && q.start === mark.start && q.end === mark.end) ?? null;
/** Why there is no translation, from the backend's code. */
export function reasonFor(code: string | null): Phrase {
  if (!code) return "The translation did not pass the checks on its meaning.";
  if (code === "limit_spent" || code.endsWith(":day")) return "Today's limit of the translation service is spent.";
  if (code.includes("rate")) return "The translation service is busy. Try again in a minute.";
  if (/setup|^auth|^model/.test(code)) return "The translation service refuses the system's key or settings. Tell an administrator.";
  return "The translation service did not answer.";
}
