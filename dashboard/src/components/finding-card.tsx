"use client";
import { Check, FileText, Play } from "lucide-react";
import { useState } from "react";
import { AlertActions } from "@/components/alert-actions";
import { Busy, ErrorNote, Facts, SeverityTag, SourceTag, StatusTag, TextLink } from "@/components/bits";
import { MarkedLine } from "@/components/marked-line";
import { Button } from "@/components/ui/button";
import { alerts } from "@/lib/api/endpoints";
import type { Alert, ReportFinding, ReportLine, ReportQuote, Severity, Timing } from "@/lib/api/types";
import { categoryLabel, languageLabel, position, speakerLabel, words } from "@/lib/format";
import { useLive } from "@/lib/live";
import { quoteEnd } from "@/lib/marks";
import { useAction } from "@/lib/use-load";
import { cn } from "@/lib/utils";

const EDGE: Record<Severity, string> = { critical: "border-l-risk-critical", high: "border-l-risk-high", medium: "border-l-risk-medium", low: "border-l-risk-low" };
const PRECISION: Record<Timing, string> = { word: "time of these words", provider: "time of the whole line", estimated: "estimated time of the whole line" };
const SOON = { now: "Within a day", days: "At a later time", none: "No time given" };
const DETAIL = { high: "Names who, where, when or how", some: "Some detail", none: "None" };
const PLAIN = { explicit: "In plain words", implied: "Only implied", unclear: "Could mean something else" };
const VERDICT = { officer_confirmed: "An officer confirmed that this needs attention", officer_unclear: "An officer could not tell from the evidence", officer_false_alarm: "An officer called this a false alarm" };

const Head = ({ children }: { children: React.ReactNode }) => <h4 className="text-sm font-semibold">{children}</h4>;
export const isEnglish = (lang: string | null) => (lang ?? "").toLowerCase().startsWith("en");

/** The words as they were said, and what they mean in English. */
export function QuoteWords({ quote, translation, unsure, language, at, className }: { /** When, in the call. */ at?: string; quote: string; translation: string | null; unsure: boolean; language: string | null; className?: string }) {
  return (
    <span className={cn("block", className)}>
      {at && <span className="text-muted-foreground tabular-nums">{at} </span>}<q lang={language ?? undefined} className="font-semibold break-words">{quote}</q>
      {translation ? <span className="mt-0.5 block break-words text-muted-foreground">{translation} <span className="text-xs">({languageLabel(language)}, machine translation{unsure && ", uncertain"})</span></span>
        : !isEnglish(language) && <span className="mt-0.5 block text-xs text-muted-foreground">{languageLabel(language)}, no translation yet</span>}
    </span>
  );
}

export const NotAgain = () => <p className="rounded-md bg-gold-soft px-3 py-2 text-sm text-gold-ink">Not found again by the newest analysis of the whole call. It stays open until an officer decides.</p>;

function Around({ lines }: { lines: ReportLine[] }) {
  return lines.map((l) => (
    <p key={l.segment_id} className="text-sm text-muted-foreground"><span className="tabular-nums">{position(l.start_time * 1000)}</span> {speakerLabel(l.speaker_id)}: <span lang={l.language ?? undefined}>{l.text}</span></p>
  ));
}

/** One finding of the report: what was said, where, why it was flagged, how serious, and what else it may mean. */
export function FindingCard({ finding: f, alert, picked, onPlay, onLine, changed }: {
  finding: ReportFinding; alert: Alert | null; picked: boolean; onPlay?: (ms: number, findingId: string, endMs?: number) => void; onLine: (segmentId: string) => void; changed: () => void;
}) {
  const { nameOf } = useLive();
  const [read, setRead] = useState(false);
  const reading = useAction();
  const done = f.verdict !== "not_verified";
  return (
    <article id={`finding-${f.finding_id}`} tabIndex={-1} aria-label={`${categoryLabel(f.threat_category)}, ${f.risk_severity}`}
      className={cn("scroll-mt-52 rounded-lg border border-l-4 bg-card print:break-inside-avoid", EDGE[f.risk_severity], picked && "ring-2 ring-ring", f.verdict === "officer_false_alarm" && "opacity-75")}>
      <header className="flex flex-wrap items-center gap-2 border-b px-4 py-3">
        <SeverityTag severity={f.risk_severity} />
        <h3 className="font-semibold">{categoryLabel(f.threat_category)}</h3>
        <span className="ml-auto flex flex-wrap items-center gap-2"><SourceTag kind={done ? "officer" : "machine"} /><StatusTag status={f.review_status} /></span>
      </header>
      <div className="space-y-4 p-4">
        {f.not_found_again && <NotAgain />}
        {Boolean(f.also_flagged_as?.length) && <p className="text-sm text-muted-foreground">The same words were also flagged as: {f.also_flagged_as!.map(categoryLabel).join(", ")}. Each has its own alert and decision.</p>}
        <div className="space-y-2">
          <Around lines={f.context_before} />
          {f.evidence.map((q: ReportQuote, i) => (
            <div key={`${q.segment_id}:${i}`} className="flex flex-wrap items-start gap-x-3 gap-y-2 rounded-md bg-muted/60 p-3">
              <div className="min-w-60 flex-1">
                <p className="text-sm text-muted-foreground"><span className="font-semibold text-foreground tabular-nums">{position(q.start_time * 1000)} to {position(q.end_time * 1000)}</span> ({PRECISION[q.timing]}) {speakerLabel(q.speaker_id)}</p>
                <p className="mt-1 text-lg leading-snug" lang={q.language ?? undefined}><MarkedLine text={q.evidence_text} marks={[{ start: 0, end: q.evidence_text.length, severity: f.risk_severity, findingId: f.finding_id, category: f.threat_category, ms: q.start_time * 1000, endMs: quoteEnd(q) }]} onPlay={onPlay} /></p>
                {q.translated_evidence ? <p className="mt-1">{q.translated_evidence} <span className="text-sm text-muted-foreground">({languageLabel(q.language)}, machine translation{q.translation_uncertain && ", uncertain"})</span></p>
                  : !isEnglish(q.language) && <p className="mt-1 text-sm text-muted-foreground">{languageLabel(q.language)}. There is no translation yet.</p>}
              </div>
              <div className="flex gap-2 print:hidden">
                {onPlay && <Button size="sm" onClick={() => onPlay(q.start_time * 1000, f.finding_id, quoteEnd(q))}><Play />Play evidence</Button>}
                <Button size="sm" variant="outline" onClick={() => onLine(q.segment_id)}><FileText />In transcript</Button>
              </div>
            </div>
          ))}
          <Around lines={f.context_after} />
        </div>
        <div className="grid gap-4 md:grid-cols-2">
          <div><Head>Why the AI flagged it</Head><p className="mt-1">{f.contextual_explanation}</p></div>
          <div><Head>How it could be innocent</Head><p className="mt-1">{f.alternative_interpretation}</p></div>
        </div>
        <div className="border-t pt-4">
          <Head>How serious it may be</Head>
          <p className="mt-1 mb-3">{f.severity_reason}</p>
          <Facts items={[
            ["Said", f.explicitness ? PLAIN[f.explicitness] : "Not assessed"], ["Detail", DETAIL[f.specificity]], ["How soon", SOON[f.immediacy]],
            ["Time mentioned", f.time_reference ? <q key="t">{f.time_reference}</q> : "None noted"], ["Who or what is named", f.mentioned_target ? <q key="w">{f.mentioned_target}</q> : "None noted"], ["AI certainty", words(f.certainty)],
          ]} />
        </div>
        <div className="grid gap-4 border-t pt-4 md:grid-cols-2">
          <div><Head>What is uncertain</Head>{f.uncertainty_notes.length ? <ul className="mt-1 list-disc space-y-1 pl-5 text-sm">{f.uncertainty_notes.map((n) => <li key={n}>{n}</li>)}</ul> : <p className="mt-1 text-sm">The AI named nothing. The transcript can still be wrong.</p>}</div>
          <div><Head>What to check</Head><ul className="mt-1 list-disc space-y-1 pl-5 text-sm">{f.recommended_review_actions.map((n) => <li key={n}>{n}</li>)}</ul></div>
        </div>
        <div className="border-t pt-4 print:hidden">
          <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1"><Head>Officer review</Head>
            <span className="text-sm text-muted-foreground">{f.assigned_officer ? `With ${nameOf(f.assigned_officer)}` : "Nobody has it yet"}</span>
            {f.alert_id && <span className="text-sm"><TextLink href={`/alerts?id=${f.alert_id}`}>Open the alert and its history</TextLink></span>}</div>
          {f.verdict !== "not_verified" && <p className="mb-2 font-medium">{VERDICT[f.verdict]}{alert?.closure && `: ${alert.closure.reason}`}</p>}
          {alert && (
            <div className="space-y-3">
              <AlertActions alert={alert} part="steps" evidenceRead={read} changed={changed} />
              {["under_review", "escalated"].includes(alert.status) && !read && (
                <div><Button variant="outline" disabled={reading.busy} onClick={() => void reading.run(async () => { await alerts.evidence(alert.alertId); setRead(true); })}>{reading.busy ? <Busy /> : <Check />}I have read this evidence</Button>{reading.error && <ErrorNote className="mt-2" error={reading.error} />}</div>
              )}
              <AlertActions alert={alert} part="decision" evidenceRead={read} changed={changed} />
            </div>
          )}
        </div>
      </div>
    </article>
  );
}
