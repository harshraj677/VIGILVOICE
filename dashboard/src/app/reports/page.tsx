"use client";
import { Download, Printer } from "lucide-react";
import { useState } from "react";
import { Busy, Empty, ErrorNote, Loading, PageHeader, Panel, Select, SourceTag } from "@/components/bits";
import { Bars, Columns, Tile } from "@/components/charts";
import { DateField } from "@/components/open-call";
import { Button } from "@/components/ui/button";
import { dashboard } from "@/lib/api/endpoints";
import { ALERT_STATUSES, INCIDENT_STATUSES, SEVERITIES, type GroupBy } from "@/lib/api/types";
import { decisionLabel, incidentStatusLabel, istDay, minutes, plural, severityLabel, shortDay, statusLabel, when } from "@/lib/format";
import { useOfficer } from "@/lib/session";
import { byCategory, daysBefore, rowsOf } from "@/lib/stats";
import { useAction, useLoad } from "@/lib/use-load";

const SPANS = [["1", "Today"], ["7", "Last 7 days"], ["30", "Last 30 days"], ["90", "Last 90 days"], ["365", "Last 365 days"], ["", "Chosen dates"]] as const;
export default function Reports() {
  const me = useOfficer();
  const today = istDay(new Date());
  const [span, setSpan] = useState("7");
  const [range, setRange] = useState({ from: daysBefore(6), to: today });
  const [groupBy, setGroupBy] = useState<GroupBy>("day");
  const { from, to } = range;
  const report = useLoad(from && to ? `report:${from}:${to}:${groupBy}` : null, (signal) => dashboard.report({ from, to, groupBy }, signal));
  const out = useAction();
  const send = (kind: "alerts" | "summary" | "print") => out.run(() => dashboard.export({ from, to, groupBy, kind }));
  const pick = (v: string) => { setSpan(v); if (!v) return; setRange({ from: daysBefore(Number(v) - 1), to: today }); setGroupBy(Number(v) > 180 ? "month" : Number(v) > 31 ? "week" : "day"); };
  const r = report.error ? null : report.data;
  const decided = r ? r.alerts.total - r.alerts.pending : 0;
  const wait = (w: { medianMinutes: number | null; from: number }) => (w.medianMinutes === null ? "None yet" : minutes(w.medianMinutes));
  const empty = r && !r.alerts.total && !r.recordings.received && !r.liveCalls.total;
  return (
    <>
      <title>Reports · VIGILVOICE</title>
      <PageHeader title="Reports" actions={<div className="flex flex-wrap gap-2 print:hidden">
        <Button variant="outline" disabled={!r || out.busy} onClick={() => send("summary")}>{out.busy ? <Busy /> : <Download />}Summary CSV</Button>
        <Button variant="outline" disabled={!r?.alerts.total || out.busy} onClick={() => send("alerts")}><Download />Alert list CSV</Button>
        <Button variant="outline" disabled={!r || out.busy} onClick={async () => { if (await send("print")) window.print(); }}><Printer />Print or save as PDF</Button></div>}>
        Counts for this prison, from its records. They describe calls, alerts and officer decisions, and never rank or score people.
      </PageHeader>
      <div className="mb-4 flex flex-wrap items-end gap-3 print:hidden">
        <Select label="Period" value={span} onChange={pick} options={SPANS} />
        <DateField label="From" value={from} max={to} onChange={(v) => { setSpan(""); setRange({ ...range, from: v }); }} />
        <DateField label="To" value={to} max={today} onChange={(v) => { setSpan(""); setRange({ ...range, to: v }); }} />
        <Select label="Count by" value={groupBy} onChange={(v) => setGroupBy(v as GroupBy)} options={[["day", "Day"], ["week", "Week, from Monday"], ["month", "Month"]]} />
        <p className="pb-2 text-sm text-muted-foreground">Exports and prints are recorded in the audit log{me.role === "auditor" ? " and hold no officer names or remarks" : ""}.</p>
      </div>
      {out.error && <ErrorNote className="mb-4" error={out.error} />}
      {report.error && <ErrorNote className="mb-4" error={report.error} retry={report.reload} />}
      {!from || !to ? <Panel><Empty title="Choose both dates" /></Panel> : report.loading ? <Panel flush><Loading rows={6} /></Panel> : r && (empty ? <Panel><Empty title="Nothing in this period">No call took place and no alert was raised. Choose a longer period.</Empty></Panel> : (
        <div className="space-y-4">
          <p className="hidden text-sm print:block">VIGILVOICE report for prison {me.prisonId}, {shortDay(r.from)} {r.from.slice(0, 4)} to {shortDay(r.to)} {r.to.slice(0, 4)} (India time). Printed {when(new Date().toISOString())} by staff number {me.staffNo}. AI findings are preliminary indicators, not proof.</p>
          <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
            <Tile label="Recordings analysed" value={r.recordings.analysed} note={`of ${r.recordings.received} received, ${r.recordings.failed} failed`} />
            <Tile label="Live calls" value={r.liveCalls.total} note={`${r.liveCalls.analysed} analysed, ${r.liveCalls.private} private`} />
            <Tile label="Alerts raised" value={r.alerts.total} note={`${r.alerts.bySource.ai ?? 0} AI findings, ${r.alerts.bySource.help_button ?? 0} help requests`} />
            <Tile label="Waiting for a decision" value={r.alerts.pending} note={`${decided} decided by an officer`} />
            <Tile label="Resolved" value={r.alerts.byStatus.resolved ?? 0} note={`${plural(r.alerts.byDecision.confirmed ?? 0, "concern")} confirmed, ${r.alerts.byDecision.unclear ?? 0} unclear`} />
            <Tile label="Dismissed" value={r.alerts.byStatus.dismissed ?? 0} note="As false alarms" />
            <Tile label="Typical wait to be taken up" value={wait(r.response.acknowledge)} note={`Median of ${plural(r.response.acknowledge.from, "alert")}`} />
            <Tile label="Typical time to a decision" value={wait(r.response.decide)} note={`Median of ${plural(r.response.decide.from, "alert")}`} />
          </div>
          {decided > 0 && decided < 30 && <p className="text-sm text-muted-foreground">With only {plural(decided, "decision")}, these counts say little about how accurate the AI is.</p>}
          <div className="grid items-start gap-4 lg:grid-cols-2 print:grid-cols-2">
            <Panel title={`Alerts by ${groupBy}`}><Columns head={groupBy} rows={r.series.map((x) => ({ key: x.start, label: shortDay(x.start), count: x.alerts }))} /></Panel>
            <Panel title={`Recordings analysed by ${groupBy}`} note="By the date of the call"><Columns head={groupBy} unit="recording" rows={r.series.map((x) => ({ key: x.start, label: shortDay(x.start), count: x.analysed }))} /></Panel>
            {r.alerts.total > 0 && <>
              <Panel title="Alerts by category" actions={<SourceTag kind="machine" />}><Bars head="Category" rows={byCategory(r.alerts.byCategory)} /></Panel>
              <Panel title="What officers decided" actions={<SourceTag kind="officer" />}>{decided ? <Bars head="Decision" rows={rowsOf(r.alerts.byDecision, decisionLabel, ["confirmed", "unclear", "false_alarm"])} /> : <p className="text-sm text-muted-foreground">No alert in this period has been decided.</p>}</Panel>
              <Panel title="Alerts by severity" note="Set by fixed rules, not by an officer"><Bars head="Severity" rows={rowsOf(r.alerts.bySeverity, (s) => severityLabel(s as "low"), SEVERITIES)} /></Panel>
              <Panel title="Alerts by status"><Bars head="Status" rows={rowsOf(r.alerts.byStatus, statusLabel, ALERT_STATUSES)} /></Panel></>}
            <Panel title="Incidents opened, by status">{Object.keys(r.incidents.byStatus).length ? <Bars head="Status" unit="incident" rows={rowsOf(r.incidents.byStatus, incidentStatusLabel, INCIDENT_STATUSES)} /> : <p className="text-sm text-muted-foreground">No incident was opened in this period.</p>}</Panel>
          </div>
        </div>
      ))}
    </>
  );
}
