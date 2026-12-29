"use client";
import { ActivityList } from "@/components/activity";
import { AlertTable } from "@/components/alert-table";
import { CallTag, Empty, ErrorNote, Loading, PageHeader, Panel, TextLink } from "@/components/bits";
import { Bars, Tile } from "@/components/charts";
import { ServiceHealth } from "@/components/health";
import { alerts, dashboard, live } from "@/lib/api/endpoints";
import { INCIDENT_STATUSES, SEVERITIES } from "@/lib/api/types";
import { incidentStatusLabel, plural, severityLabel, shortId, timeOfDay } from "@/lib/format";
import { useLiveEvent, useRefreshOnReconnect } from "@/lib/live";
import { reviews } from "@/lib/rules";
import { useOfficer } from "@/lib/session";
import { byCategory, rowsOf } from "@/lib/stats";
import { useLoad } from "@/lib/use-load";
import { useEffect } from "react";

export default function Overview() {
  const reviewer = reviews(useOfficer().role);
  const totals = useLoad("summary", (signal) => dashboard.summary(signal));
  const queue = useLoad(reviewer ? "urgent" : null, (signal) => alerts.list({ status: ["open", "acknowledged", "under_review", "escalated"], sort: "urgent", limit: 10 }, signal));
  const calls = useLoad(reviewer ? "live-now" : null, (signal) => live.list({ limit: 200 }, signal));
  const { reload: count } = totals;
  const reload = () => { count(); queue.reload(); calls.reload(); };
  useRefreshOnReconnect(reload);
  useLiveEvent((e) => {
    if (e.type.startsWith("alert.") || e.type.startsWith("incident.")) { count(); queue.reload(); }
    if (e.type.startsWith("session.")) { count(); calls.reload(); }
  });
  // Recordings send no event, and a capture worker that stops sends none either.
  useEffect(() => { const t = setInterval(count, 30_000); return () => clearInterval(t); }, [count]);
  const t = totals.error ? null : totals.data;
  const show = (v: (s: NonNullable<typeof t>) => React.ReactNode) => (totals.error ? "Not read" : t ? v(t) : "…");
  const now = calls.data?.sessions.filter((s) => s.status !== "ended" && s.status !== "ending");
  const openIncidents = t ? (t.incidents.open ?? 0) + (t.incidents.in_progress ?? 0) : 0;
  const doneIncidents = t ? (t.incidents.resolved ?? 0) + (t.incidents.closed ?? 0) : 0;
  return (
    <>
      <title>Command centre · VIGILVOICE</title>
      <PageHeader title="Command centre">{reviewer ? "What needs an officer now. All times are India time." : "Totals for this prison. Your role does not open calls or alerts."}</PageHeader>
      {totals.error && <ErrorNote className="mb-4" error={totals.error} retry={count} />}
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-3">
        <Tile label="Waiting for a decision" value={show((s) => s.alerts.pending)} note={t && `${t.alerts.byStatus.open ?? 0} not taken up yet`} />
        <Tile label="Live calls now" value={show((s) => s.live.active)} note={t && `${t.live.monitored} confirmed as monitored${t.live.private ? `, ${t.live.private} private` : ""}`} />
        <Tile label="Alerts raised today" value={show((s) => s.alerts.today)} note="AI findings and help requests" />
        <Tile label="Recordings received" value={show((s) => s.recordings.received)} note={t && `${t.recordings.waiting} waiting or in progress`} />
        <Tile label="Recordings analysed" value={show((s) => s.recordings.analysed)} note={t && `${t.recordings.failed} failed`} />
        <Tile label="Open incidents" value={show(() => openIncidents)} note={t && `${doneIncidents} resolved or closed`} />
      </div>
      <div className="mt-4 grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_23rem]">
        <div className="min-w-0 space-y-4">
          {reviewer && <Panel title="Most urgent" flush actions={<TextLink href="/alerts">Open the full queue</TextLink>}>
            {queue.error && <div className="p-4"><ErrorNote error={queue.error} retry={queue.reload} /></div>}
            {queue.loading ? <Loading rows={6} /> : queue.data && (queue.data.alerts.length ? <AlertTable alerts={queue.data.alerts} /> : <Empty title="Nothing is waiting">New alerts appear here by themselves. Upload a recording or start a call to begin.</Empty>)}
          </Panel>}
          {t?.activity && <Panel title="Recent officer activity" flush>{t.activity.length ? <ActivityList acts={t.activity} /> : <p className="p-4 text-sm text-muted-foreground">No officer has acted on an alert or incident yet.</p>}</Panel>}
          {!reviewer && <ServiceHealth />}
        </div>
        <div className="space-y-4">
          {reviewer && <Panel title="Live calls" flush actions={<TextLink href="/live">All calls</TextLink>}>
            {calls.error ? <div className="p-4"><ErrorNote error={calls.error} retry={calls.reload} /></div> : calls.loading ? <Loading rows={2} /> : !now?.length ? <p className="p-4 text-sm text-muted-foreground">No call is in progress.</p>
              : <ul className="divide-y">{now.slice(0, 6).map((s) => <li key={s.sessionId} className="flex items-center justify-between gap-2 px-4 py-2.5"><span><TextLink href={`/live?id=${s.sessionId}`}>{s.inmate ? `${s.inmate.prisonerNo} ${s.inmate.name}` : `Call ${shortId(s.sessionId)}`}</TextLink> <span className="block text-sm text-muted-foreground">Call {shortId(s.sessionId)}, from {timeOfDay(s.createdAt)}</span></span><CallTag session={s} /></li>)}</ul>}
          </Panel>}
          {!totals.error && <Panel title="Today by severity">{!t ? <Loading rows={2} /> : t.alerts.today ? <Bars head="Severity" rows={rowsOf(t.alerts.todayBySeverity, (s) => severityLabel(s as "low"), SEVERITIES)} /> : <p className="text-sm text-muted-foreground">No alerts today.</p>}</Panel>}
          {t && t.alerts.today > 0 && <Panel title="Today by category"><Bars head="Category" rows={byCategory(t.alerts.todayByCategory)} /></Panel>}
          {t && openIncidents + doneIncidents > 0 && <Panel title="Incidents" note={plural(openIncidents + doneIncidents, "incident")}><Bars head="Status" unit="incident" rows={rowsOf(t.incidents, incidentStatusLabel, INCIDENT_STATUSES)} /></Panel>}
        </div>
      </div>
    </>
  );
}
