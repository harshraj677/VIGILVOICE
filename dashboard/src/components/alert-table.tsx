"use client";
import Link from "next/link";
import { SeverityTag, StatusTag } from "@/components/bits";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Alert } from "@/lib/api/types";
import { ago, categoryLabel, position, when } from "@/lib/format";
import { useLive } from "@/lib/live";

export function AlertTable({ alerts, compact }: { alerts: Alert[]; compact?: boolean }) {
  const { nameOf } = useLive();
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
            <TableCell><Link className="font-medium text-primary underline decoration-input underline-offset-3 hover:decoration-primary" href={`/alerts?id=${a.alertId}`}>{categoryLabel(a.category)}</Link></TableCell>
            <TableCell className="tabular-nums">{position(a.startMs)}</TableCell>
            <TableCell><StatusTag status={a.status} /></TableCell>
            {!compact && <><TableCell>{a.assignedTo ? nameOf(a.assignedTo) : "Nobody yet"}</TableCell><TableCell className="pr-4 text-muted-foreground" title={when(a.createdAt)}>{ago(a.createdAt)}</TableCell></>}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
