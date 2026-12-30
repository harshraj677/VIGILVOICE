"use client";
import { AlertTriangle, ChevronDown, CircleAlert, Info, Loader2, OctagonAlert, RefreshCw } from "lucide-react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import type { ApiError } from "@/lib/api/client";
import type { AlertStatus, HistoryEntry, LiveSession, Severity } from "@/lib/api/types";
import { actorLabel, callView, historyLabel, incidentStatusLabel, isStandIn, severityLabel, statusLabel, when, type MonitoringView } from "@/lib/format";
import { cn } from "@/lib/utils";

export function PageHeader({ title, children, actions }: { title: string; children?: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <header className="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {children && <p className="mt-1 max-w-[70ch] text-muted-foreground">{children}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </header>
  );
}

export function Panel({ title, note, actions, children, className, flush }: {
  title?: string; note?: React.ReactNode; actions?: React.ReactNode; children: React.ReactNode; className?: string; flush?: boolean;
}) {
  return (
    <section className={cn("min-w-0 rounded-lg border bg-card print:break-inside-avoid", className)}>
      {title && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-3">
          <div>
            <h2 className="font-semibold">{title}</h2>
            {note && <p className="text-sm text-muted-foreground">{note}</p>}
          </div>
          {actions}
        </div>
      )}
      <div className={flush ? "" : "p-4"}>{children}</div>
    </section>
  );
}

const tag = "inline-flex items-center gap-1 whitespace-nowrap rounded-sm px-1.5 py-0.5 text-xs font-semibold";
/** Severity is always a word with an icon. Red belongs to critical alone. */
export function SeverityTag({ severity }: { severity: Severity }) {
  const look = {
    critical: ["bg-destructive text-white", OctagonAlert],
    high: ["bg-high-soft text-high ring-1 ring-high/40", AlertTriangle],
    medium: ["bg-gold-soft text-gold-ink ring-1 ring-gold/50", CircleAlert],
    low: ["bg-muted text-muted-foreground ring-1 ring-border", Info],
    info: ["text-muted-foreground ring-1 ring-border", Info],
  } as const;
  const [style, Icon] = look[severity];
  return <span className={cn(tag, style)}><Icon className="size-3" aria-hidden />{severityLabel(severity)}</span>;
}
export function StatusTag({ status, incident }: { status: AlertStatus | string; incident?: boolean }) {
  const style = ["resolved", "closed", "dismissed"].includes(status) ? "bg-muted text-muted-foreground"
    : status === "open" ? "bg-primary text-primary-foreground" : "bg-secondary text-secondary-foreground";
  return <span className={cn(tag, style)}>{incident ? incidentStatusLabel(status) : statusLabel(status)}</span>;
}
export function ToneTag({ view }: { view: Pick<MonitoringView, "label" | "tone"> }) {
  const style = { good: "bg-good-soft text-good", wait: "bg-gold-soft text-gold-ink", bad: "bg-high-soft text-high", quiet: "bg-muted text-muted-foreground" }[view.tone];
  return <span className={cn(tag, style)}><span aria-hidden className="size-1.5 rounded-full bg-current" />{view.label}</span>;
}
export const CallTag = ({ session }: { session: LiveSession }) => <ToneTag view={callView(session)} />;
/** Marks what a demo's or a test's local stand-in produced, so that nobody takes it for an AI's work. */
export const StandInTag = ({ model }: { model: string | null | undefined }) =>
  isStandIn(model) && <span className={cn(tag, "bg-navy text-white")}>TEST STAND-IN, not a real AI</span>;
/** Who a call is between, in words an officer knows. */
export const Between = ({ session: s }: { session: LiveSession }) => (
  <>
    <span className="block font-semibold">{s.inmate ? `${s.inmate.prisonerNo} ${s.inmate.name}` : "Prisoner not recorded"}</span>
    <span className="block text-sm text-muted-foreground">to {s.contact ? `${s.contact.relation}, number ending ${s.contact.phoneEnding}` : "a contact that is not recorded"}</span>
  </>
);
/** Marks what a machine produced and what a person decided. */
export function SourceTag({ kind }: { kind: "machine" | "officer" | "dictionary" }) {
  return kind === "dictionary" ? <span className={cn(tag, "border border-input")}>Exact match with the code word list</span> : kind === "machine"
    ? <span className={cn(tag, "border border-dashed border-input text-muted-foreground")}>AI finding, not verified</span>
    : <span className={cn(tag, "bg-good-soft text-good")}>Officer decision</span>;
}

export function ErrorNote({ error, retry, className }: { error: ApiError; retry?: () => void; className?: string }) {
  return (
    <div role="alert" className={cn("flex flex-wrap items-center gap-3 rounded-md border border-high/40 bg-high-soft px-3 py-2 text-sm text-high", className)}>
      <AlertTriangle className="size-4 shrink-0" aria-hidden />
      <span className="min-w-0 flex-1">{error.message}</span>
      {retry && <Button size="sm" variant="outline" onClick={retry}><RefreshCw />Try again</Button>}
    </div>
  );
}
export function Empty({ title, children, action }: { title: string; children?: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="px-4 py-10 text-center">
      <p className="font-medium">{title}</p>
      {children && <p className="mx-auto mt-1 max-w-[52ch] text-sm text-muted-foreground">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}
/** Something the backend cannot do yet. Said plainly, never filled with invented data. */
export function Unavailable({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-3 rounded-md border border-dashed border-input bg-muted/60 px-3 py-2.5 text-sm">
      <Info className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
      <div><p className="font-medium">{title}</p><p className="text-muted-foreground">{children}</p></div>
    </div>
  );
}
export function Loading({ rows = 4, label = "Loading" }: { rows?: number; label?: string }) {
  return (
    <div role="status" className="space-y-3 p-4">
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }, (_, i) => <Skeleton key={i} className="h-9 w-full" />)}
    </div>
  );
}
export const Busy = () => <Loader2 className="animate-spin" aria-hidden />;

export function Select({ label, value, onChange, options, className, hideLabel }: {
  label: string; value: string; onChange: (v: string) => void; options: readonly (readonly [string, string])[]; className?: string; hideLabel?: boolean;
}) {
  return (
    <label className={cn("block text-sm", className)}>
      <span className={hideLabel ? "sr-only" : "mb-1 block font-medium"}>{label}</span>
      <span className="relative block">
        <select value={value} onChange={(e) => onChange(e.target.value)}
          className="h-9 w-full appearance-none rounded-md border border-input bg-card pr-8 pl-3">
          {options.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
        </select>
        <ChevronDown aria-hidden className="pointer-events-none absolute top-2.5 right-2.5 size-4 text-muted-foreground" />
      </span>
    </label>
  );
}

/** A small labelled control, lined up with Select. */
export const Labelled = ({ label, className, children }: { label: string; className?: string; children: React.ReactNode }) =>
  <label className={cn("block text-sm", className)}><span className="mb-1 block font-medium">{label}</span>{children}</label>;

export function Facts({ items }: { items: [string, React.ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[repeat(auto-fill,minmax(11rem,1fr))] gap-x-6 gap-y-3 text-sm">
      {items.map(([k, v]) => <div key={k} className="min-w-0"><dt className="text-muted-foreground">{k}</dt><dd className="mt-0.5 font-medium break-words">{v}</dd></div>)}
    </dl>
  );
}

export function Timeline({ entries, subject, nameOf }: { entries: HistoryEntry[]; subject: "alert" | "incident"; nameOf: (id: string) => string }) {
  return (
    <ol className="relative ml-1.5 border-l-2 border-border">
      {entries.map((h) => {
        const officer = h.officerId !== null && h.actor !== "device:help_button";
        const to = h.detail?.assignedTo;
        return (
          <li key={h.historyId} className="relative pb-4 pl-5 last:pb-0">
            <span aria-hidden className={cn("absolute top-1.5 -left-[7px] size-3 rounded-full ring-2 ring-card", officer ? "bg-primary" : "bg-gold")} />
            <p className="text-sm">
              <span className="font-semibold">{historyLabel(h, subject)}</span>
              <span className="text-muted-foreground"> by {actorLabel(h, nameOf)}</span>
              {h.fromStatus && h.toStatus && h.fromStatus !== h.toStatus && (
                <span className="text-muted-foreground">, {(subject === "alert" ? statusLabel : incidentStatusLabel)(h.fromStatus).toLowerCase()} to {(subject === "alert" ? statusLabel : incidentStatusLabel)(h.toStatus).toLowerCase()}</span>
              )}
              {h.action === "assigned" && typeof to === "string" && <span className="text-muted-foreground"> to {nameOf(to)}</span>}
              {h.action === "severity_raised" && <span className="text-muted-foreground"> from {String(h.detail?.from)} to {String(h.detail?.to)}</span>}
            </p>
            {h.note && <p className="mt-1 max-w-[65ch] text-sm break-words whitespace-pre-wrap">{h.note}</p>}
            <time dateTime={h.at} className="text-xs text-muted-foreground">{when(h.at)}</time>
          </li>
        );
      })}
    </ol>
  );
}

export const TextLink = ({ href, children }: { href: string; children: React.ReactNode }) =>
  <Link href={href} className="font-medium text-primary underline decoration-input underline-offset-3 hover:decoration-primary">{children}</Link>;
