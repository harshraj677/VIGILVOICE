"use client";
import Link from "next/link";
import { SeverityTag, StatusTag } from "@/components/bits";
import { QuoteWords, Why } from "@/components/finding-card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Alert } from "@/lib/api/types";
import { ago, categoryLabel, position, timeSpan, when } from "@/lib/format";
import { useLive } from "@/lib/live";
import { useWords } from "@/lib/language";

export function AlertTable({ alerts, compact }: { alerts: Alert[]; compact?: boolean }) {
  const { nameOf } = useLive();
  const { lang, t, l } = useWords();
  // The table fits its box: where the box is narrow, the last columns become a line under the words.
  return (
    <div className="@container">
    <Table>
      <TableHeader><TableRow className="[&>th]:whitespace-normal">
        <TableHead className="pl-4">{t("Severity")}</TableHead><TableHead className="w-full">{t("What the system noticed")}</TableHead><TableHead className="@max-2xl:hidden">{t("Status")}</TableHead>
        {!compact && <><TableHead className="@max-2xl:hidden">{t("Officer")}</TableHead><TableHead className="pr-4 @max-2xl:hidden">{t("Raised")}</TableHead></>}
      </TableRow></TableHeader>
      <TableBody>
        {alerts.map((a) => {
          const officer = a.assignedTo ? nameOf(a.assignedTo) : t("Nobody yet");
          return (
            <TableRow key={a.alertId} className="[&>td]:align-top [&>td]:whitespace-normal [&>td]:py-3">
              <TableCell className="pl-4"><SeverityTag severity={a.severity} /></TableCell>
              <TableCell className="min-w-0"><Link className="font-medium text-primary underline decoration-input underline-offset-3 hover:decoration-primary" href={`/alerts?id=${a.alertId}`}>{l(categoryLabel(a.category))}</Link>
                {!a.preview && a.startMs !== null && <span className="ml-2 text-muted-foreground tabular-nums">{t("at {time}", { time: position(a.startMs) })}</span>}
                {a.preview?.words.map((w, i) => <QuoteWords key={i} className="mt-1 text-sm" at={timeSpan(w, lang)} quote={w.quote} translation={w.translation} unsure={w.translationUnsure} language={w.language} localized={w.localized} />)}
                {a.preview && <Why preview={a.preview} callId={a.callId} className="mt-1 line-clamp-3 text-sm text-muted-foreground" />}
                {a.preview?.notFoundAgain && <span className="mt-1 block text-sm text-gold-ink">{t("Not found again by the newest analysis")}</span>}
                <span className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-muted-foreground @2xl:hidden"><StatusTag status={a.status} />{!compact && <><span>{officer}</span><span title={when(a.createdAt, lang)}>{ago(a.createdAt, undefined, lang)}</span></>}</span></TableCell>
              <TableCell className="min-w-28 @max-2xl:hidden"><StatusTag status={a.status} /></TableCell>
              {!compact && <><TableCell className="min-w-28 @max-2xl:hidden">{officer}</TableCell><TableCell className="min-w-24 pr-4 text-muted-foreground @max-2xl:hidden" title={when(a.createdAt, lang)}>{ago(a.createdAt, undefined, lang)}</TableCell></>}
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
    </div>
  );
}
