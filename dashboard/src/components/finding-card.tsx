"use client";
import { Check, FileText, Play } from "lucide-react";
import { useState } from "react";
import { AlertActions } from "@/components/alert-actions";
import { Busy, ErrorNote, Facts, SeverityTag, SourceTag, StatusTag, TextLink } from "@/components/bits";
import { AiText, NotTranslated, Title } from "@/components/language-bar";
import { MarkedLine } from "@/components/marked-line";
import { Button } from "@/components/ui/button";
import { VoiceFit } from "@/components/voice";
import { alerts } from "@/lib/api/endpoints";
import type { Alert, AlertPreview, ReportFinding, ReportLine, ReportQuote, Severity, Timing } from "@/lib/api/types";
import { categoryLabel, languageLabel, position, severityLabel, speakerLabel, words } from "@/lib/format";
import { quoteIn, readable, type Phrase } from "@/lib/i18n";
import { useWordsState } from "@/lib/list-words";
import { useLive } from "@/lib/live";
import { quoteEnd } from "@/lib/marks";
import { useWords } from "@/lib/language";
import { useTranslated } from "@/lib/report-language";
import { useAction } from "@/lib/use-load";
import { cn } from "@/lib/utils";

const EDGE: Record<Severity, string> = { critical: "border-l-risk-critical", high: "border-l-risk-high", medium: "border-l-risk-medium", low: "border-l-risk-low", info: "border-l-border" };
const PRECISION: Record<Timing, Phrase> = { word: "time of these words", provider: "time of the whole line", estimated: "estimated time of the whole line" };
const SOON = { now: "Within a day", days: "At a later time", none: "No time given" } as const;
const DETAIL = { high: "Names who, where, when or how", some: "Some detail", none: "None" } as const;
const PLAIN = { explicit: "In plain words", implied: "Only implied", unclear: "Could mean something else" } as const;
const VERDICT = { officer_confirmed: "An officer confirmed that this needs attention", officer_unclear: "An officer could not tell from the evidence", officer_false_alarm: "An officer called this a false alarm" } as const;

const Head = ({ p }: { p: Phrase }) => <h4 className="text-sm font-semibold"><Title p={p} /></h4>;
export const isEnglish = (lang: string | null) => (lang ?? "").toLowerCase().startsWith("en");

/** In a list: the words as they were said, and what they mean in the language of the page. The English
 *  stands in until there is a translation; the report and the alert always have it. */
export function QuoteWords({ quote, translation, unsure, language, at, className, localized }: { localized?: { text: string; unsure: boolean } | null; /** When, in the call. */ at?: string; quote: string; translation: string | null; unsure: boolean; language: string | null; className?: string }) {
  const { lang, t } = useWords();
  const own = lang === "en" ? null : localized;
  const known = lang !== "en" && readable(lang, quote, language);
  return (
    <span className={cn("block", className)}>
      {at && <span className="text-muted-foreground tabular-nums">{at} </span>}<q lang={language ?? undefined} className="font-semibold break-words">{quote}</q>
      {own ? <span className="mt-0.5 block break-words text-muted-foreground"><span lang={lang}>{own.text}</span> <span className="text-xs">({languageLabel(language, lang)}, {t("In this language, by machine")}{own.unsure && `, ${t("uncertain")}`})</span></span>
        : known ? null
        : translation ? <span className="mt-0.5 block break-words text-muted-foreground"><span lang="en">{translation}</span> <span className="text-xs">({languageLabel(language, lang)}, {t(lang === "en" ? "machine translation" : "In English, by machine")}{unsure && `, ${t("uncertain")}`})</span></span>
        : !isEnglish(language) && <span className="mt-0.5 block text-xs text-muted-foreground">{languageLabel(language, lang)}, {t("no translation yet")}</span>}
    </span>
  );
}

/** Why an alert was raised, in a list. lib/list-words.ts gets the translation; until then it says that this is English. */
export function Why({ preview: p, callId, className }: { preview: AlertPreview; callId: string; className?: string }) {
  const { lang, t } = useWords();
  const own = lang === "en" ? null : p.explanationLocalized;
  const state = useWordsState({ callId, preview: p });
  return <span className={cn("block", className)}>{t("Why:")} {own ? own.text : <>{lang !== "en" && <span className="font-medium text-gold-ink">[{t(state)}] </span>}<span lang="en">{p.explanation}</span></>}</span>;
}

export function NotAgain() {
  const { t } = useWords();
  return <p className="rounded-md bg-gold-soft px-3 py-2 text-sm text-gold-ink">{t("Not found again by the newest analysis of the whole call. It stays open until an officer decides.")}</p>;
}

/** What a quote means: in English unless it is English and, on a page in another language, in that
 *  unless it was said in it. Each says that a machine made it. The quote itself is never changed. */
export function QuoteMeaning({ quote, language, english, unsure, segmentId, mark }: {
  quote: string; language: string | null; english: string | null; unsure: boolean; segmentId: string; mark: { start: number; end: number } | null | undefined;
}) {
  const { lang, t } = useWords();
  const { found } = useTranslated();
  const own = quoteIn(found, segmentId, mark);
  const by = (p: Phrase, doubt: boolean) => <span className="text-sm text-muted-foreground">({t(p)}{doubt && `, ${t("uncertain")}`})</span>;
  return (
    <>
      {english ? <p className="mt-1 break-words"><span lang="en">{english}</span> {lang !== "en" ? by("In English, by machine", unsure) : <span className="text-sm text-muted-foreground">({languageLabel(language, lang)}, {t("machine translation")}{unsure && `, ${t("uncertain")}`})</span>}</p>
        : !isEnglish(language) && <p className="mt-1 text-sm text-muted-foreground">{t("{language}. There is no translation yet.", { language: languageLabel(language, lang) })}</p>}
      {lang !== "en" && !readable(lang, quote, language) && <p className="mt-1 break-words">{own ? <><span lang={lang}>{own.text}</span> {by("In this language, by machine", own.uncertain)}</> : <>{t("In this language, by machine")}: <NotTranslated /></>}</p>}
    </>
  );
}

function Around({ lines }: { lines: ReportLine[] }) {
  const { l: named } = useWords();
  return lines.map((l) => (
    <p key={l.segment_id} className="text-sm text-muted-foreground"><span className="tabular-nums">{position(l.start_time * 1000)}</span> {named(speakerLabel(l.speaker_id))}: <span lang={l.language ?? undefined}>{l.text}</span></p>
  ));
}

/** One finding of the report: what was said, where, why it was flagged, how serious, and what else it may mean. */
export function FindingCard({ finding: f, alert, picked, onPlay, onLine, changed }: {
  finding: ReportFinding; alert: Alert | null; picked: boolean; onPlay?: (ms: number, findingId: string, endMs?: number) => void; onLine: (segmentId: string) => void; changed: () => void;
}) {
  const { nameOf } = useLive();
  const { lang, t, l } = useWords();
  const [read, setRead] = useState(false);
  const reading = useAction();
  const done = f.verdict !== "not_verified";
  return (
    <article id={`finding-${f.finding_id}`} tabIndex={-1} aria-label={`${l(categoryLabel(f.threat_category))}, ${l(severityLabel(f.risk_severity))}`}
      className={cn("scroll-mt-60 rounded-lg border border-l-4 bg-card print:break-inside-avoid", EDGE[f.risk_severity], picked && "ring-2 ring-ring", f.verdict === "officer_false_alarm" && "opacity-75")}>
      <header className="flex flex-wrap items-center gap-2 border-b px-4 py-3">
        <SeverityTag severity={f.risk_severity} />
        <h3 className="min-w-0 font-semibold break-words">{l(categoryLabel(f.threat_category))}</h3>
        <span className="ml-auto flex flex-wrap items-center gap-2"><SourceTag kind={done ? "officer" : "machine"} /><StatusTag status={f.review_status} /></span>
      </header>
      <div className="space-y-4 p-4">
        {f.not_found_again && <NotAgain />}
        {Boolean(f.also_flagged_as?.length) && <p className="text-sm text-muted-foreground">{t("The same words were also flagged as: {list}. Each has its own alert and decision.", { list: f.also_flagged_as!.map((c) => l(categoryLabel(c))).join(", ") })}</p>}
        <div className="space-y-2">
          <Around lines={f.context_before} />
          {f.evidence.map((q: ReportQuote, i) => (
            <div key={`${q.segment_id}:${i}`} className="flex flex-wrap items-start gap-x-3 gap-y-2 rounded-md bg-muted/60 p-3">
              <div className="min-w-0 flex-1 basis-60">
                <p className="text-sm text-muted-foreground"><span className="font-semibold text-foreground tabular-nums">{t("{from} to {to}", { from: position(q.start_time * 1000), to: position(q.end_time * 1000) })}</span> ({t(PRECISION[q.timing])}) {l(speakerLabel(q.speaker_id))}. {t("Original words, {language}", { language: languageLabel(q.language, lang) })}</p>
                <p className="mt-1 text-lg leading-snug" lang={q.language ?? undefined}><MarkedLine text={q.evidence_text} marks={[{ start: 0, end: q.evidence_text.length, severity: f.risk_severity, findingId: f.finding_id, category: f.threat_category, ms: q.start_time * 1000, endMs: quoteEnd(q) }]} onPlay={onPlay} /></p>
                <QuoteMeaning quote={q.evidence_text} language={q.language} english={q.translated_evidence} unsure={q.translation_uncertain} segmentId={q.segment_id} mark={q.mark} />
              </div>
              <div className="flex gap-2 print:hidden">
                {onPlay && <Button size="sm" onClick={() => onPlay(q.start_time * 1000, f.finding_id, quoteEnd(q))}><Play />{t("Play evidence")}</Button>}
                <Button size="sm" variant="outline" onClick={() => onLine(q.segment_id)}><FileText />{t("In transcript")}</Button>
              </div>
            </div>
          ))}
          <Around lines={f.context_after} />
        </div>
        <div className="grid gap-4 md:grid-cols-2">
          <div><Head p="Why the AI flagged it" /><p className="mt-1 break-words"><AiText>{f.contextual_explanation}</AiText></p></div>
          <div><Head p="How it could be innocent" /><p className="mt-1 break-words"><AiText>{f.alternative_interpretation}</AiText></p></div>
        </div>
        {f.voice && <div className="border-t pt-4"><Head p="How the voice sounded" /><VoiceFit voice={f.voice} className="mt-1" /></div>}
        <div className="border-t pt-4">
          <Head p="How serious it may be" />
          <p className="mt-1 mb-3 break-words"><AiText>{f.severity_reason}</AiText></p>
          <Facts items={[
            [t("Said"), t(f.explicitness ? PLAIN[f.explicitness] : "Not assessed")], [t("Detail"), t(DETAIL[f.specificity])], [t("How soon"), t(SOON[f.immediacy])],
            [t("Time mentioned"), f.time_reference ? <q key="t">{f.time_reference}</q> : t("None noted")], [t("Who or what is named"), f.mentioned_target ? <q key="w">{f.mentioned_target}</q> : t("None noted")], [t("AI certainty"), l(words(f.certainty))],
          ]} />
        </div>
        <div className="grid gap-4 border-t pt-4 md:grid-cols-2">
          <div><Head p="What is uncertain" />{f.uncertainty_notes.length ? <ul className="mt-1 list-disc space-y-1 pl-5 text-sm">{f.uncertainty_notes.map((n) => <li key={n} className="break-words"><AiText>{n}</AiText></li>)}</ul> : <p className="mt-1 text-sm">{t("The AI named nothing. The transcript can still be wrong.")}</p>}</div>
          <div><Head p="What to check" /><ul className="mt-1 list-disc space-y-1 pl-5 text-sm">{f.recommended_review_actions.map((n) => <li key={n} className="break-words"><AiText>{n}</AiText></li>)}</ul></div>
        </div>
        <div className="border-t pt-4 print:hidden">
          <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1"><Head p="Officer review" />
            <span className="text-sm text-muted-foreground">{f.assigned_officer ? t("With {name}", { name: nameOf(f.assigned_officer) }) : t("Nobody has it yet")}</span>
            {f.alert_id && <span className="text-sm"><TextLink href={`/alerts?id=${f.alert_id}`}>{t("Open the alert and its history")}</TextLink></span>}</div>
          {f.verdict !== "not_verified" && <p className="mb-2 font-medium">{t(VERDICT[f.verdict])}{alert?.closure && `: ${alert.closure.reason}`}</p>}
          {alert && (
            <div className="space-y-3">
              <AlertActions alert={alert} part="steps" evidenceRead={read} changed={changed} />
              {["under_review", "escalated"].includes(alert.status) && !read && (
                <div><Button variant="outline" disabled={reading.busy} onClick={() => void reading.run(async () => { await alerts.evidence(alert.alertId); setRead(true); })}>{reading.busy ? <Busy /> : <Check />}{t("I have read this evidence")}</Button>{reading.error && <ErrorNote className="mt-2" error={reading.error} />}</div>
              )}
              <AlertActions alert={alert} part="decision" evidenceRead={read} changed={changed} />
            </div>
          )}
        </div>
      </div>
    </article>
  );
}
