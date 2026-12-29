"use client";
import { ChevronDown, Languages } from "lucide-react";
import { useId } from "react";
import { Busy } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { isLang, LANGS, reasonFor, textIn, type Phrase } from "@/lib/i18n";
import { Said, useWords } from "@/lib/language";
import { useTranslated } from "@/lib/report-language";
import { cn } from "@/lib/utils";

/** The languages side by side, next to a report. The same choice as in the top bar. Real radio buttons: the arrow keys and screen readers work as anywhere else. */
export function LanguageToggle({ className }: { className?: string }) {
  const { lang, setLang, t } = useWords();
  const name = useId();
  return (
    <fieldset className={cn("flex items-center gap-2 print:hidden", className)}>
      <legend className="sr-only">{t("Language")}</legend>
      <Languages className="size-4 text-muted-foreground" aria-hidden />
      <span className="inline-flex rounded-md border border-input bg-card p-0.5">
        {LANGS.map(([value, own]) => (
          <label key={value} lang={value} className={cn("cursor-pointer rounded-sm px-3 py-1 text-sm leading-6 font-medium has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ring", lang === value ? "bg-primary text-primary-foreground" : "hover:bg-accent")}>
            <input type="radio" name={name} value={value} checked={lang === value} onChange={() => setLang(value)} className="sr-only" />{own}
          </label>
        ))}
      </span>
    </fieldset>
  );
}

/** Shows the English beside the translation, on the screen too. */
export function BothLanguages({ className }: { className?: string }) {
  const { lang, both, setBoth, t } = useWords();
  return lang !== "en" && <label className={cn("flex items-center gap-2 text-sm print:hidden", className)}><input type="checkbox" className="size-4 accent-(--primary)" checked={both} onChange={(e) => setBoth(e.target.checked)} />{t("Show the English original too")}</label>;
}

/** In another language: that a machine translated it, and how far it is or why there is none. */
export function LanguageStatus({ className }: { className?: string }) {
  const { lang, t } = useWords();
  const { found, error, loading, slow, again } = useTranslated();
  const failed = found?.state === "unavailable" || found?.state === "partial";
  return lang !== "en" && (
    <div className={cn("space-y-1.5 text-sm", className)}>
      <p className="text-muted-foreground"><Title p="AI-generated translation of the English report. It can be wrong. The original words of the call decide." /></p>
      <div role="status">
        {loading && <p className="flex items-center gap-2"><Busy />{t("Loading the translation")}</p>}
        {found?.state === "waiting" && <p className="flex items-center gap-2 rounded-md bg-gold-soft px-3 py-2 text-gold-ink"><Busy /><span>{t("The translation is being made. Until then the English original is shown, marked as such.")}{slow && ` ${t("This is taking longer than usual. The translation service may not be running.")}`}</span></p>}
        {(failed || error) && (
          <div className="flex flex-wrap items-center gap-3 rounded-md border border-high/40 bg-high-soft px-3 py-2 text-high">
            <p className="min-w-0 flex-1"><strong className="font-semibold">{t(found?.state === "partial" ? "Some texts have no translation. They are shown in the original and marked." : "Translation unavailable. The original report is shown.")}</strong> {error ? <Said>{error.message}</Said> : t(reasonFor(found?.reason ?? null))}</p>
            <Button size="sm" variant="outline" className="print:hidden" onClick={again}>{t("Try again")}</Button>
          </div>
        )}
      </div>
    </div>
  );
}

/** For an alert. A report has it beside its summary. */
export function LanguageBar() {
  const { lang, t } = useWords();
  return lang !== "en" && (
    <section aria-label={t("Language")} className="rounded-lg border bg-card px-4 py-3"><LanguageStatus /><BothLanguages className="mt-2" /></section>
  );
}

/** The language of the whole dashboard, in the top bar and before signing in. */
export function LanguageSelect({ className }: { className?: string }) {
  const { lang, setLang, t } = useWords();
  return (
    <label className={cn("relative inline-flex items-center print:hidden", className)}>
      <span className="sr-only">{t("Language")}</span>
      <Languages className="pointer-events-none absolute left-2 size-4 text-muted-foreground" aria-hidden />
      <select data-language value={lang} title={t("Language")} onChange={(e) => { if (isLang(e.target.value)) setLang(e.target.value); }}
        className="h-9 appearance-none rounded-md border border-input bg-card pr-7 pl-8 text-sm font-medium hover:bg-accent">
        {LANGS.map(([value, own]) => <option key={value} value={value} lang={value}>{own}</option>)}
      </select>
      <ChevronDown className="pointer-events-none absolute right-2 size-3.5 text-muted-foreground" aria-hidden />
    </label>
  );
}

/** Says that a text is not in the language of the page. */
export function NotTranslated() {
  const { lang, t } = useWords();
  const { found, loading } = useTranslated();
  const coming = loading || found?.state === "waiting";
  return <span lang={lang} className="ml-1 inline-block rounded-sm bg-gold-soft px-1.5 py-0.5 text-xs font-medium text-gold-ink">{t(coming ? "Being translated" : "Translation unavailable")}</span>;
}

/** The English that a translation was made from: when asked for, and on paper always unless `alone`. */
export function Original({ alone, children }: { alone?: boolean; children: React.ReactNode }) {
  const { both, t } = useWords();
  return <span className={cn("mt-1 block text-sm font-normal text-muted-foreground", !both && (alone ? "hidden" : "hidden print:block"))}>{t("Original in English")}: <span lang="en">{children}</span></span>;
}

/** What the AI, or a rule of the system, wrote about the call, in the officer's language.
 *  `alone`: paper has the chosen language only. */
export function AiText({ alone, children: text }: { alone?: boolean; children: string }) {
  const { lang, t } = useWords();
  const { found } = useTranslated();
  if (lang === "en") return text;
  const own = textIn(found, text);
  if (!own) return <><span lang="en">{text}</span> <NotTranslated /></>;
  return <><span lang={lang}>{own.text}</span>{own.uncertain && <span className="text-sm text-muted-foreground"> ({t("translation uncertain")})</span>}<Original alone={alone}>{text}</Original></>;
}

/** A heading of the report. On paper a report in another language has the English too. */
export function Title({ p }: { p: Phrase }) {
  const { lang, both, t } = useWords();
  return lang === "en" ? p : <>{t(p)}<span lang="en" className={cn("font-normal text-muted-foreground", !both && "hidden print:inline")}> / {p}</span></>;
}
