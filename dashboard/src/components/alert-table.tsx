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
  return (
    <Table>
      <TableHeader><TableRow>
        <TableHead className="pl-4">{t("Severity")}</TableHead><TableHead>{t("What the system noticed")}</TableHead><TableHead>{t("In the call")}</TableHead><TableHead>{t("Status")}</TableHead>
        {!compact && <><TableHead>{t("Officer")}</TableHead><TableHead className="pr-4">{t("Raised")}</TableHead></>}
      </TableRow></TableHeader>
      <TableBody>
        {alerts.map((a) => (
          <TableRow key={a.alertId}>
            <TableCell className="pl-4"><SeverityTag severity={a.severity} /></TableCell>
            <TableCell className={a.preview ? "min-w-64 whitespace-normal" : undefined}><Link className="font-medium text-primary underline decoration-input underline-offset-3 hover:decoration-primary" href={`/alerts?id=${a.alertId}`}>{l(categoryLabel(a.category))}</Link>
              {a.preview?.words.map((w, i) => <QuoteWords key={i} className="mt-1 text-sm" at={timeSpan(w, lang)} quote={w.quote} translation={w.translation} unsure={w.translationUnsure} language={w.language} localized={w.localized} />)}
              {a.preview && <Why preview={a.preview} className="mt-1 line-clamp-3 text-sm text-muted-foreground" />}
              {a.preview?.notFoundAgain && <span className="mt-1 block text-sm text-gold-ink">{t("Not found again by the newest analysis")}</span>}</TableCell>
            <TableCell className="tabular-nums">{position(a.startMs)}</TableCell>
            <TableCell><StatusTag status={a.status} /></TableCell>
            {!compact && <><TableCell>{a.assignedTo ? nameOf(a.assignedTo) : t("Nobody yet")}</TableCell><TableCell className="pr-4 text-muted-foreground" title={when(a.createdAt, lang)}>{ago(a.createdAt, undefined, lang)}</TableCell></>}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
