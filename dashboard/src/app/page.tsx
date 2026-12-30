"use client";
import { ActivityList } from "@/components/activity";
import { AlertTable } from "@/components/alert-table";
import { CallTag, Empty, ErrorNote, Loading, PageHeader, Panel, TextLink } from "@/components/bits";
import { Bars, Tile } from "@/components/charts";
import { ServiceHealth } from "@/components/health";
import { alerts, dashboard, live, spoken } from "@/lib/api/endpoints";
import { INCIDENT_STATUSES, SEVERITIES } from "@/lib/api/types";
import { incidentStatusLabel, severityLabel, shortId, timeOfDay } from "@/lib/format";
import { useListWords } from "@/lib/list-words";
import { useLiveEvent, useRefreshOnReconnect } from "@/lib/live";
import { reviews } from "@/lib/rules";
import { useOfficer } from "@/lib/session";
import { byCategory, rowsOf } from "@/lib/stats";
import { useLoad } from "@/lib/use-load";
import { FileAudio, FileCheck2, FolderOpen, Hourglass, Radio, Siren } from "lucide-react";
import { useEffect } from "react";
import { useWords } from "@/lib/language";

export default function Overview() {
  const { lang, t, tn, l } = useWords();
  const reviewer = reviews(useOfficer().role);
  const totals = useLoad("summary", (signal) => dashboard.summary(signal));
  const queue = useLoad(reviewer ? `urgent:${lang}` : null, (signal) => alerts.list({ status: ["open", "acknowledged", "under_review", "escalated"], sort: "urgent", limit: 10, quotes: "true", ...spoken(lang) }, signal));
  const calls = useLoad(reviewer ? "live-now" : null, (signal) => live.list({ limit: 200 }, signal));
  useListWords(queue.data?.alerts, queue.reload);
  const { reload: count } = totals;
  const reload = () => { count(); queue.reload(); calls.reload(); };
  useRefreshOnReconnect(reload);
  useLiveEvent((e) => {
    if (e.type.startsWith("alert.") || e.type.startsWith("incident.")) { count(); queue.reload(); }
    if (e.type.startsWith("session.")) { count(); calls.reload(); }
  });
  // Recordings send no event, and a capture worker that stops sends none either.
  useEffect(() => { const t = setInterval(count, 30_000); return () => clearInterval(t); }, [count]);
  const sum = totals.error ? null : totals.data;
  const show = (v: (s: NonNullable<typeof sum>) => React.ReactNode) => (totals.error ? t("Not read") : sum ? v(sum) : "…");
  const now = calls.data?.sessions.filter((s) => s.status !== "ended" && s.status !== "ending");
  const openIncidents = sum ? (sum.incidents.open ?? 0) + (sum.incidents.in_progress ?? 0) : 0;
  const doneIncidents = sum ? (sum.incidents.resolved ?? 0) + (sum.incidents.closed ?? 0) : 0;
  return (
    <>
      <title>{`${t("Command centre")} · VIGILVOICE`}</title>
      <PageHeader title={t("Command centre")}>{reviewer ? t("What needs an officer now. All times are India time.") : t("Totals for this prison. Your role does not open calls or alerts.")}</PageHeader>
      {totals.error && <ErrorNote className="mb-4" error={totals.error} retry={count} />}
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-3">
        <Tile icon={Hourglass} label={t("Waiting for a decision")} value={show((s) => s.alerts.pending)} note={sum && t("{n} not taken up yet", { n: sum.alerts.byStatus.open ?? 0 })} />
        <Tile icon={Radio} label={t("Live calls now")} value={show((s) => s.live.active)} note={sum && (sum.live.private ? t("{n} confirmed as monitored, {m} private", { n: sum.live.monitored, m: sum.live.private }) : t("{n} confirmed as monitored", { n: sum.live.monitored }))} />
        <Tile icon={Siren} label={t("Alerts raised today")} value={show((s) => s.alerts.today)} note={t("AI findings and help requests")} />
        <Tile icon={FileAudio} label={t("Recordings received")} value={show((s) => s.recordings.received)} note={sum && t("{n} waiting or in progress", { n: sum.recordings.waiting })} />
        <Tile icon={FileCheck2} label={t("Recordings analysed")} value={show((s) => s.recordings.analysed)} note={sum && t("{n} failed", { n: sum.recordings.failed })} />
        <Tile icon={FolderOpen} label={t("Open incidents")} value={show(() => openIncidents)} note={sum && t("{n} resolved or closed", { n: doneIncidents })} />
      </div>
      <div className="mt-4 grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_23rem]">
        <div className="min-w-0 space-y-4">
          {reviewer && <Panel title={t("Most urgent")} flush actions={<TextLink href="/alerts">{t("Open the full queue")}</TextLink>}>
            {queue.error && <div className="p-4"><ErrorNote error={queue.error} retry={queue.reload} /></div>}
            {queue.loading ? <Loading rows={6} /> : queue.data && (queue.data.alerts.length ? <AlertTable alerts={queue.data.alerts} /> : <Empty title={t("Nothing is waiting")}>{t("New alerts appear here by themselves. Upload a recording or start a call to begin.")}</Empty>)}
          </Panel>}
          {sum?.activity && <Panel title={t("Recent officer activity")} flush>{sum.activity.length ? <ActivityList acts={sum.activity} /> : <p className="p-4 text-sm text-muted-foreground">{t("No officer has acted on an alert or incident yet.")}</p>}</Panel>}
          {!reviewer && <ServiceHealth />}
        </div>
        <div className="space-y-4">
          {reviewer && <Panel title={t("Live calls")} flush actions={<TextLink href="/live">{t("All calls")}</TextLink>}>
            {calls.error ? <div className="p-4"><ErrorNote error={calls.error} retry={calls.reload} /></div> : calls.loading ? <Loading rows={2} /> : !now?.length ? <p className="p-4 text-sm text-muted-foreground">{t("No call is in progress.")}</p>
              : <ul className="divide-y">{now.slice(0, 6).map((s) => <li key={s.sessionId} className="flex items-center justify-between gap-2 px-4 py-2.5"><span><TextLink href={`/live?id=${s.sessionId}`}>{s.inmate ? `${s.inmate.prisonerNo} ${s.inmate.name}` : t("Call {id}", { id: shortId(s.sessionId) })}</TextLink> <span className="block text-sm text-muted-foreground">{t("Call {id}", { id: shortId(s.sessionId) })}, {t("from {time}", { time: timeOfDay(s.createdAt) })}</span></span><CallTag session={s} /></li>)}</ul>}
          </Panel>}
          {!totals.error && <Panel title={t("Today by severity")}>{!sum ? <Loading rows={2} /> : sum.alerts.today ? <Bars head={t("Severity")} rows={rowsOf(sum.alerts.todayBySeverity, (s) => l(severityLabel(s as "low")), SEVERITIES)} /> : <p className="text-sm text-muted-foreground">{t("No alerts today.")}</p>}</Panel>}
          {sum && sum.alerts.today > 0 && <Panel title={t("Today by category")}><Bars head={t("Category")} rows={byCategory(sum.alerts.todayByCategory, l)} /></Panel>}
          {sum && openIncidents + doneIncidents > 0 && <Panel title={t("Incidents")} note={tn(openIncidents + doneIncidents, "{n} incident", "{n} incidents")}><Bars head={t("Status")} unit="incident" rows={rowsOf(sum.incidents, (s) => l(incidentStatusLabel(s)), INCIDENT_STATUSES)} /></Panel>}
        </div>
      </div>
    </>
  );
}
