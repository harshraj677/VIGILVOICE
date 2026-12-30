"use client";
import { AlertTriangle, CircleAlert, Info, OctagonAlert } from "lucide-react";
import type { CallReport, Severity } from "@/lib/api/types";
import { categoryShort, position, severityLabel } from "@/lib/format";
import { lanes } from "@/lib/marks";
import { useWords } from "@/lib/language";
import { cn } from "@/lib/utils";

const FILL: Record<Severity, string> = { critical: "bg-risk-critical", high: "bg-risk-high", medium: "bg-risk-medium", low: "bg-risk-low", info: "bg-muted-foreground/50" };
const ICON = { critical: OctagonAlert, high: AlertTriangle, medium: CircleAlert, low: Info, info: Info };

/** When each quote was said: one lane for each category. Selecting a mark plays the call from there. */
export function EvidenceTimeline({ report, now, length, onPick }: {
  report: CallReport; now: number | null; length: number | null; onPick: (ms: number, findingId: string, endMs?: number) => void;
}) {
  const { t, l } = useWords();
  const total = length ?? (report.duration ?? 0) * 1000;
  const rows = lanes(report, total).filter((r) => r.spots.length);
  if (!rows.length || !total) return null;
  const shown = (["critical", "high", "medium", "low"] as const).filter((s) => rows.some((r) => r.spots.some((x) => x.severity === s)));
  return (
    <section aria-label={t("Where the findings are in the call")} className="border-t pt-3">
      <ul className="space-y-1">
        {rows.map((row) => (
          <li key={row.category} className="grid items-center gap-x-3 sm:grid-cols-[9rem_minmax(0,1fr)]">
            <span className="min-w-0 text-sm break-words">{l(categoryShort(row.category))}</span>
            <span className="relative mx-[9px] block h-6">
              <span aria-hidden className="absolute inset-x-0 top-1/2 h-px bg-border" />
              {now !== null && <span aria-hidden className="absolute inset-y-0 w-0.5 bg-primary" style={{ left: `${Math.min(100, (now / total) * 100)}%` }} />}
              {row.spots.map((s, i) => (
                <button key={i} type="button" onClick={() => onPick(s.ms, s.findingId, s.endMs)} title={`${l(severityLabel(s.severity))} ${t("at {time}", { time: position(s.ms) })}: “${s.quote}”${s.translation ? ` (${s.translation})` : ""}`}
                  aria-label={`${l(severityLabel(s.severity))}, ${l(categoryShort(row.category))}, ${t("at {time}", { time: position(s.ms) })}: ${s.quote}`}
                  className="group absolute inset-y-0 min-w-6" style={{ left: `min(${s.left}%, calc(100% - 1.5rem))`, width: `${s.width}%` }}>
                  <span className={cn("absolute inset-x-0 top-1/2 h-3 -translate-y-1/2 rounded-sm ring-2 ring-card group-hover:h-4", FILL[s.severity])} />
                </button>
              ))}
            </span>
          </li>
        ))}
      </ul>
      <div className="mt-1 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-xs text-muted-foreground sm:pl-[9.75rem]">
        <span className="tabular-nums">0:00</span>
        <span className="flex flex-wrap gap-3">{shown.map((s) => { const Icon = ICON[s]; return <span key={s} className="flex items-center gap-1"><span aria-hidden className={cn("size-2.5 rounded-xs", FILL[s])} /><Icon className="size-3" aria-hidden />{l(severityLabel(s))}</span>; })}</span>
        <span className="tabular-nums">{position(total)}</span>
      </div>
    </section>
  );
}
