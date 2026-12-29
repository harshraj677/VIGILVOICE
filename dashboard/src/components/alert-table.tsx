"use client";
import Link from "next/link";
import { SeverityTag, StatusTag } from "@/components/bits";
import { QuoteWords } from "@/components/finding-card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Alert } from "@/lib/api/types";
import { ago, categoryLabel, position, timeSpan, when } from "@/lib/format";
import { useLive } from "@/lib/live";
import { useWords } from "@/lib/report-language";

export function AlertTable({ alerts, compact }: { alerts: Alert[]; compact?: boolean }) {
  const { nameOf } = useLive();
  const { l } = useWords();
  return (
    <Table>
      <TableHeader><TableRow>
        <TableHead className="pl-4">Severity</TableHead><TableHead>What the system noticed</TableHead><TableHead>In the call</TableHead><TableHead>Status</TableHead>
        {!compact && <><TableHead>Officer</TableHead><TableHead className="pr-4">Raised</TableHead></>}
      </TableRow></TableHeader>
      <TableBody>
        {alerts.map((a) => (
          <TableRow key={a.alertId}>
            <TableCell className="pl-4"><SeverityTag severity={a.severity} /></TableCell>
            <TableCell className={a.preview ? "min-w-64 whitespace-normal" : undefined}><Link className="font-medium text-primary underline decoration-input underline-offset-3 hover:decoration-primary" href={`/alerts?id=${a.alertId}`}>{l(categoryLabel(a.category))}</Link>
              {a.preview?.words.map((w, i) => <QuoteWords key={i} className="mt-1 text-sm" at={timeSpan(w)} quote={w.quote} translation={w.translation} unsure={w.translationUnsure} language={w.language} />)}
              {a.preview && <span className="mt-1 line-clamp-3 text-sm text-muted-foreground">Why: {a.preview.explanation}</span>}
              {a.preview?.notFoundAgain && <span className="mt-1 block text-sm text-gold-ink">Not found again by the newest analysis</span>}</TableCell>
            <TableCell className="tabular-nums">{position(a.startMs)}</TableCell>
            <TableCell><StatusTag status={a.status} /></TableCell>
            {!compact && <><TableCell>{a.assignedTo ? nameOf(a.assignedTo) : "Nobody yet"}</TableCell><TableCell className="pr-4 text-muted-foreground" title={when(a.createdAt)}>{ago(a.createdAt)}</TableCell></>}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
