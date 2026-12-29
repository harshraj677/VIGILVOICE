"use client";
import { Languages } from "lucide-react";
import { Busy } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { LANGS, reasonFor, textIn, type Phrase } from "@/lib/i18n";
import { useTranslated, useWords } from "@/lib/report-language";
import { cn } from "@/lib/utils";

/** English or Kannada. Real radio buttons: the arrow keys and screen readers work as anywhere else. */
export function LanguageToggle({ className }: { className?: string }) {
  const { lang, setLang } = useWords();
  return (
    <fieldset className={cn("flex items-center gap-2 print:hidden", className)}>
      <legend className="sr-only">Report language, <span lang="kn">ವರದಿಯ ಭಾಷೆ</span></legend>
      <Languages className="size-4 text-muted-foreground" aria-hidden />
      <span className="inline-flex rounded-md border border-input bg-card p-0.5">
        {LANGS.map(([value, name]) => (
          <label key={value} lang={value} className={cn("cursor-pointer rounded-sm px-3 py-1 text-sm leading-6 font-medium has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ring", lang === value ? "bg-primary text-primary-foreground" : "hover:bg-accent")}>
            <input type="radio" name="report-language" value={value} checked={lang === value} onChange={() => setLang(value)} className="sr-only" />{name}
          </label>
        ))}
      </span>
    </fieldset>
  );
}

/** Shows the English beside the Kannada, on the screen too. */
export function BothLanguages({ className }: { className?: string }) {
  const { lang, both, setBoth, t } = useWords();
  return lang === "kn" && <label className={cn("flex items-center gap-2 text-sm print:hidden", className)}><input type="checkbox" className="size-4 accent-(--primary)" checked={both} onChange={(e) => setBoth(e.target.checked)} />{t("Show the English original too")}</label>;
}

/** In Kannada: that a machine translated it, and how far it is or why there is none. */
export function LanguageStatus({ className }: { className?: string }) {
  const { lang, t } = useWords();
  const { kannada, error, loading, slow, again } = useTranslated();
  const failed = kannada?.state === "unavailable" || kannada?.state === "partial";
  return lang === "kn" && (
    <div className={cn("space-y-1.5 text-sm", className)}>
      <p className="text-muted-foreground"><Title p="AI-generated translation of the English report. It can be wrong. The original words of the call decide." /></p>
      <div role="status">
        {loading && <p className="flex items-center gap-2"><Busy />{t("Loading the Kannada text")}</p>}
        {kannada?.state === "waiting" && <p className="flex items-center gap-2 rounded-md bg-gold-soft px-3 py-2 text-gold-ink"><Busy /><span>{t("The Kannada translation is being made. Until then the English original is shown, marked as such.")}{slow && ` ${t("This is taking longer than usual. The translation service may not be running.")}`}</span></p>}
        {(failed || error) && (
          <div className="flex flex-wrap items-center gap-3 rounded-md border border-high/40 bg-high-soft px-3 py-2 text-high">
            <p className="min-w-0 flex-1"><strong className="font-semibold">{t(kannada?.state === "partial" ? "Some texts have no translation. They are shown in the original and marked." : "Translation unavailable. The original report is shown.")}</strong> <span lang="en">(Translation unavailable)</span> {error ? <span lang="en">{error.message}</span> : t(reasonFor(kannada?.reason ?? null))}</p>
            <Button size="sm" variant="outline" className="print:hidden" onClick={again}>{t("Try again")}</Button>
          </div>
        )}
      </div>
    </div>
  );
}

/** All of it in a bar of its own, for an alert. A report has it beside its summary. */
export function LanguageBar() {
  const { lang, t } = useWords();
  return (
    <section aria-label={t("Report language")} className={cn("rounded-lg border bg-card px-4 py-3", lang === "en" && "print:hidden")}>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2"><LanguageToggle /><BothLanguages /></div>
      <LanguageStatus className="mt-2" />
    </section>
  );
}

/** Says that a text on a Kannada page is not in Kannada. */
export function NoKannada() {
  const { t } = useWords();
  const { kannada, loading } = useTranslated();
  const coming = loading || kannada?.state === "waiting";
  return <span lang="kn" className="ml-1 inline-block rounded-sm bg-gold-soft px-1.5 py-0.5 text-xs font-medium text-gold-ink">{t(coming ? "Being translated" : "Translation unavailable")} <span lang="en">({coming ? "being translated" : "Translation unavailable"})</span></span>;
}

/** The English that a Kannada text was made from: when asked for, and on paper always unless `alone`. */
export function Original({ alone, children }: { alone?: boolean; children: React.ReactNode }) {
  const { both, t } = useWords();
  return <span className={cn("mt-1 block text-sm font-normal text-muted-foreground", !both && (alone ? "hidden" : "hidden print:block"))}>{t("Original in English")}: <span lang="en">{children}</span></span>;
}

/** What the AI, or a rule of the system, wrote about the call, in the officer's language.
 *  `alone`: paper has the chosen language only. */
export function AiText({ alone, children: text }: { alone?: boolean; children: string }) {
  const { lang, t } = useWords();
  const { kannada } = useTranslated();
  if (lang === "en") return text;
  const found = textIn(kannada, text);
  if (!found) return <><span lang="en">{text}</span> <NoKannada /></>;
  return <><span lang="kn">{found.text}</span>{found.uncertain && <span className="text-sm text-muted-foreground"> ({t("translation uncertain")})</span>}<Original alone={alone}>{text}</Original></>;
}

/** A heading of the report. On paper a Kannada report has both languages. */
export function Title({ p }: { p: Phrase }) {
  const { lang, both, t } = useWords();
  return lang === "en" ? p : <>{t(p)}<span lang="en" className={cn("font-normal text-muted-foreground", !both && "hidden print:inline")}> / {p}</span></>;
}
