"use client";
import { Download, Printer } from "lucide-react";
import { useState } from "react";
import { Busy, Empty, ErrorNote, Loading, PageHeader, Panel, Select, SourceTag } from "@/components/bits";
import { Bars, Columns, Tile } from "@/components/charts";
import { DateField } from "@/components/open-call";
import { Button } from "@/components/ui/button";
import { dashboard } from "@/lib/api/endpoints";
import { ALERT_STATUSES, INCIDENT_STATUSES, SEVERITIES, type GroupBy } from "@/lib/api/types";
import { decisionLabel, incidentStatusLabel, istDay, minutes, severityLabel, shortDay, statusLabel, when } from "@/lib/format";
import { useOfficer } from "@/lib/session";
import { byCategory, daysBefore, rowsOf } from "@/lib/stats";
import { useAction, useLoad } from "@/lib/use-load";
import { useWords } from "@/lib/language";

const SPANS = [["1", "Today"], ["7", "Last 7 days"], ["30", "Last 30 days"], ["90", "Last 90 days"], ["365", "Last 365 days"], ["", "Chosen dates"]] as const;
const BY = { day: ["Day", "Alerts by day", "Recordings analysed by day"], week: ["Week", "Alerts by week", "Recordings analysed by week"], month: ["Month", "Alerts by month", "Recordings analysed by month"] } as const;
export default function Reports() {
  const { lang, t, tn, l } = useWords();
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
  const wait = (w: { medianMinutes: number | null; from: number }) => (w.medianMinutes === null ? t("None yet") : minutes(w.medianMinutes, lang));
  const empty = r && !r.alerts.total && !r.recordings.received && !r.liveCalls.total;
  return (
    <>
      <title>{`${t("Reports")} · VIGILVOICE`}</title>
      <PageHeader title={t("Reports")} actions={<div className="flex flex-wrap gap-2 print:hidden">
        <Button variant="outline" disabled={!r || out.busy} onClick={() => send("summary")}>{out.busy ? <Busy /> : <Download />}{t("Summary CSV")}</Button>
        <Button variant="outline" disabled={!r?.alerts.total || out.busy} onClick={() => send("alerts")}><Download />{t("Alert list CSV")}</Button>
        <Button variant="outline" disabled={!r || out.busy} onClick={async () => { if (await send("print")) window.print(); }}><Printer />{t("Print or save as PDF")}</Button></div>}>
        {t("Counts for this prison, from its records. They describe calls, alerts and officer decisions, and never rank or score people.")}
      </PageHeader>
      <div className="mb-4 flex flex-wrap items-end gap-3 print:hidden">
        <Select label={t("Period")} value={span} onChange={pick} options={SPANS.map(([v, name]) => [v, t(name)] as const)} />
        <DateField label={t("From")} value={from} max={to} onChange={(v) => { setSpan(""); setRange({ ...range, from: v }); }} />
        <DateField label={t("To")} value={to} max={today} onChange={(v) => { setSpan(""); setRange({ ...range, to: v }); }} />
        <Select label={t("Count by")} value={groupBy} onChange={(v) => setGroupBy(v as GroupBy)} options={[["day", t("Day")], ["week", t("Week, from Monday")], ["month", t("Month")]]} />
        <p className="pb-2 text-sm text-muted-foreground">{t(me.role === "auditor" ? "Exports and prints are recorded in the audit log and hold no officer names or remarks." : "Exports and prints are recorded in the audit log.")}</p>
      </div>
      {out.error && <ErrorNote className="mb-4" error={out.error} />}
      {report.error && <ErrorNote className="mb-4" error={report.error} retry={report.reload} />}
      {!from || !to ? <Panel><Empty title={t("Choose both dates")} /></Panel> : report.loading ? <Panel flush><Loading rows={6} /></Panel> : r && (empty ? <Panel><Empty title={t("Nothing in this period")}>{t("No call took place and no alert was raised. Choose a longer period.")}</Empty></Panel> : (
        <div className="space-y-4">
          <p className="hidden text-sm print:block">{t("VIGILVOICE report for prison {prison}, {from} to {to} (India time). Printed {time} by staff number {number}. AI findings are preliminary indicators, not proof.", { prison: me.prisonId ?? "", from: `${shortDay(r.from, lang)} ${r.from.slice(0, 4)}`, to: `${shortDay(r.to, lang)} ${r.to.slice(0, 4)}`, time: when(new Date().toISOString(), lang), number: me.staffNo })}</p>
          <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
            <Tile label={t("Recordings analysed")} value={r.recordings.analysed} note={t("of {n} received, {m} failed", { n: r.recordings.received, m: r.recordings.failed })} />
            <Tile label={t("Live calls")} value={r.liveCalls.total} note={t("{n} analysed, {m} private", { n: r.liveCalls.analysed, m: r.liveCalls.private })} />
            <Tile label={t("Alerts raised")} value={r.alerts.total} note={t("{n} AI findings, {m} help requests", { n: r.alerts.bySource.ai ?? 0, m: r.alerts.bySource.help_button ?? 0 })} />
            <Tile label={t("Waiting for a decision")} value={r.alerts.pending} note={t("{n} decided by an officer", { n: decided })} />
            <Tile label={t("Resolved")} value={r.alerts.byStatus.resolved ?? 0} note={t((r.alerts.byDecision.confirmed ?? 0) === 1 ? "{n} concern confirmed, {m} unclear" : "{n} concerns confirmed, {m} unclear", { n: r.alerts.byDecision.confirmed ?? 0, m: r.alerts.byDecision.unclear ?? 0 })} />
            <Tile label={t("Dismissed")} value={r.alerts.byStatus.dismissed ?? 0} note={t("As false alarms")} />
            <Tile label={t("Typical wait to be taken up")} value={wait(r.response.acknowledge)} note={tn(r.response.acknowledge.from, "Median of {n} alert", "Median of {n} alerts")} />
            <Tile label={t("Typical time to a decision")} value={wait(r.response.decide)} note={tn(r.response.decide.from, "Median of {n} alert", "Median of {n} alerts")} />
          </div>
          {decided > 0 && decided < 30 && <p className="text-sm text-muted-foreground">{tn(decided, "With only {n} decision, these counts say little about how accurate the AI is.", "With only {n} decisions, these counts say little about how accurate the AI is.")}</p>}
          <div className="grid items-start gap-4 lg:grid-cols-2 print:grid-cols-2">
            <Panel title={t(BY[groupBy][1])}><Columns head={t(BY[groupBy][0])} rows={r.series.map((x) => ({ key: x.start, label: shortDay(x.start, lang), count: x.alerts }))} /></Panel>
            <Panel title={t(BY[groupBy][2])} note={t("By the date of the call")}><Columns head={t(BY[groupBy][0])} unit="recording" rows={r.series.map((x) => ({ key: x.start, label: shortDay(x.start, lang), count: x.analysed }))} /></Panel>
            {r.alerts.total > 0 && <>
              <Panel title={t("Alerts by category")} actions={<SourceTag kind="machine" />}><Bars head={t("Category")} rows={byCategory(r.alerts.byCategory, l)} /></Panel>
              <Panel title={t("What officers decided")} actions={<SourceTag kind="officer" />}>{decided ? <Bars head={t("Decision")} rows={rowsOf(r.alerts.byDecision, (s) => l(decisionLabel(s)), ["confirmed", "unclear", "false_alarm"])} /> : <p className="text-sm text-muted-foreground">{t("No alert in this period has been decided.")}</p>}</Panel>
              <Panel title={t("Alerts by severity")} note={t("Set by fixed rules, not by an officer")}><Bars head={t("Severity")} rows={rowsOf(r.alerts.bySeverity, (s) => l(severityLabel(s as "low")), SEVERITIES)} /></Panel>
              <Panel title={t("Alerts by status")}><Bars head={t("Status")} rows={rowsOf(r.alerts.byStatus, (s) => l(statusLabel(s)), ALERT_STATUSES)} /></Panel></>}
            <Panel title={t("Incidents opened, by status")}>{Object.keys(r.incidents.byStatus).length ? <Bars head={t("Status")} unit="incident" rows={rowsOf(r.incidents.byStatus, (s) => l(incidentStatusLabel(s)), INCIDENT_STATUSES)} /> : <p className="text-sm text-muted-foreground">{t("No incident was opened in this period.")}</p>}</Panel>
          </div>
        </div>
      ))}
    </>
  );
}
