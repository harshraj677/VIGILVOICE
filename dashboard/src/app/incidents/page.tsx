"use client";
import { ArrowLeft, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { AlertTable } from "@/components/alert-table";
import { Ask } from "@/components/ask";
import { Empty, ErrorNote, Facts, Loading, PageHeader, Panel, Select, SeverityTag, StatusTag, TextLink, Timeline } from "@/components/bits";
import { NewIncident } from "@/components/new-incident";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { alerts, incidents } from "@/lib/api/endpoints";
import { FINDING_CATEGORIES, INCIDENT_STATUSES, SEVERITIES } from "@/lib/api/types";
import { ago, categoryLabel, categoryShort, incidentStatusLabel, position, severityLabel, shortId, when, words } from "@/lib/format";
import type { Phrase } from "@/lib/i18n";
import { useLive, useLiveEvent, useRefreshOnReconnect } from "@/lib/live";
import { incidentRules, type Rule } from "@/lib/rules";
import { useOfficer } from "@/lib/session";
import { useAction, useLoad, usePages } from "@/lib/use-load";
import { useWords } from "@/lib/language";

export default function Incidents() {
  const { t } = useWords();
  const id = useSearchParams().get("id");
  return (
    <>
      <title>{`${t("Incidents")} · VIGILVOICE`}</title>
      {id ? <Detail key={id} id={id} /> : <List />}
    </>
  );
}

const categories = (l: (x: string) => string) => [...FINDING_CATEGORIES, "help_request", "other"].map((c) => [c, l(categoryShort(c))] as const);
const severities = (l: (x: string) => string) => SEVERITIES.map((s) => [s, l(severityLabel(s))] as const);

function List() {
  const { lang, t, l } = useWords();
  const router = useRouter();
  const { nameOf } = useLive();
  const [status, setStatus] = useState("active");
  const [severity, setSeverity] = useState("");
  const [category, setCategory] = useState("");
  const [owner, setOwner] = useState("");
  const [picking, setPicking] = useState(false);
  const [chosen, setChosen] = useState<string[] | null>(null);
  const query = { status: status === "active" ? ["open", "in_progress"] : status, severity, category, assignedTo: owner, limit: 50 };
  const list = usePages(`incidents:${JSON.stringify(query)}`, async (cursor, signal) => {
    const page = await incidents.list({ ...query, cursor }, signal);
    return { items: page.incidents, nextCursor: page.nextCursor };
  });
  useRefreshOnReconnect(list.reload);
  useLiveEvent((e) => { if (e.type.startsWith("incident.")) list.reload(); });
  return (
    <>
      <PageHeader title={t("Incidents")} actions={<Button onClick={() => setPicking(true)}><Plus />{t("Open an incident")}</Button>}>{t("Follow-up that an officer opened from one or more alerts. The system never opens one by itself.")}</PageHeader>
      {picking && <PickAlerts title={t("Choose alerts for the incident")} submit={t("Continue")} exclude={[]} onClose={() => setPicking(false)} onPick={async (ids) => { setChosen(ids); }} />}
      {chosen && !picking && <NewIncident alertIds={chosen} suggested="" onClose={() => setChosen(null)} onCreated={(i) => router.push(`/incidents?id=${i}`)} />}
      <Panel flush>
        <div className="grid grid-cols-2 gap-3 border-b p-4 md:grid-cols-4">
          <Select label={t("Status")} value={status} onChange={setStatus} options={[["active", t("Open or in progress")], ["", t("All")], ...INCIDENT_STATUSES.map((s) => [s, l(incidentStatusLabel(s))] as const)]} />
          <Select label={t("Severity")} value={severity} onChange={setSeverity} options={[["", t("All")], ...severities(l)]} />
          <Select label={t("Category")} value={category} onChange={setCategory} options={[["", t("All")], ...categories(l)]} />
          <Select label={t("Officer")} value={owner} onChange={setOwner} options={[["", t("Anyone")], ["me", t("Me")]]} />
        </div>
        {list.error && <div className="p-4"><ErrorNote error={list.error} retry={list.reload} /></div>}
        {list.loading ? <Loading /> : list.items && !list.items.length ? <Empty title={t("No incidents here")}>{status === "active" ? t("No follow-up is open. Take up an alert first, then open an incident from it.") : t("No incident matches these filters.")}</Empty> : list.items && (
          <Table>
            <TableHeader><TableRow><TableHead className="pl-4">{t("Incident")}</TableHead><TableHead>{t("Severity")}</TableHead><TableHead>{t("Status")}</TableHead><TableHead className="max-md:hidden">{t("Category")}</TableHead><TableHead className="max-md:hidden">{t("Officer")}</TableHead><TableHead className="pr-4 max-md:hidden">{t("Changed")}</TableHead></TableRow></TableHeader>
            <TableBody>{list.items.map((i) => (
              <TableRow key={i.incidentId}>
                <TableCell className="max-w-80 pl-4 whitespace-normal"><TextLink href={`/incidents?id=${i.incidentId}`}>{i.title}</TextLink>
                  <span className="block text-xs text-muted-foreground md:hidden">{l(categoryShort(i.category))}, {nameOf(i.assignedTo)}, {ago(i.updatedAt, undefined, lang)}</span></TableCell>
                <TableCell><SeverityTag severity={i.severity} /></TableCell><TableCell><StatusTag incident status={i.status} /></TableCell>
                <TableCell className="max-md:hidden">{l(categoryShort(i.category))}</TableCell><TableCell className="max-md:hidden">{nameOf(i.assignedTo)}</TableCell><TableCell className="pr-4 text-muted-foreground max-md:hidden" title={when(i.updatedAt, lang)}>{ago(i.updatedAt, undefined, lang)}</TableCell>
              </TableRow>))}</TableBody>
          </Table>
        )}
        {list.hasMore && <div className="border-t p-3 text-center"><Button variant="outline" onClick={list.more}>{t("Load more")}</Button></div>}
      </Panel>
    </>
  );
}

/** Alerts that may join an incident: taken up by an officer and not dismissed. */
function PickAlerts({ title, submit, exclude, onPick, onClose }: { title: string; submit: string; exclude: string[]; onPick: (ids: string[]) => Promise<void>; onClose: () => void }) {
  const { lang, t, l } = useWords();
  const [ids, setIds] = useState<string[]>([]);
  const { busy, error, run } = useAction();
  const found = useLoad("linkable", (signal) => alerts.list({ status: ["acknowledged", "under_review", "escalated", "resolved"], limit: 100 }, signal));
  const rows = found.data?.alerts.filter((a) => !exclude.includes(a.alertId));
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="bg-card">
        <DialogHeader><DialogTitle>{title}</DialogTitle><DialogDescription>{t("Only alerts that an officer has taken up can join. New and dismissed alerts are not listed.")}</DialogDescription></DialogHeader>
        {found.error && <ErrorNote error={found.error} retry={found.reload} />}
        {found.loading ? <Loading rows={3} /> : !rows?.length ? !found.error && <Empty title={t("No alert can be added")}>{t("Acknowledge an alert first.")}</Empty> : (
          <ul className="max-h-80 divide-y overflow-y-auto rounded-md border">{rows.map((a) => (
            <li key={a.alertId}><label className="flex cursor-pointer items-center gap-3 px-3 py-2 hover:bg-accent/60">
              <Checkbox checked={ids.includes(a.alertId)} onCheckedChange={(on) => setIds((x) => (on ? [...x, a.alertId] : x.filter((v) => v !== a.alertId)))} />
              <SeverityTag severity={a.severity} /><span className="min-w-0 flex-1 text-sm">{l(categoryLabel(a.category))}<span className="block text-muted-foreground">{t("Call {id} at {time}", { id: shortId(a.callId), time: position(a.startMs) })}, {ago(a.createdAt, undefined, lang)}</span></span>
            </label></li>))}</ul>
        )}
        {error && <ErrorNote error={error} />}
        <DialogFooter><Button variant="outline" onClick={onClose}>{t("Cancel")}</Button><Button disabled={!ids.length || ids.length > 50 || busy} onClick={async () => { if (await run(() => onPick(ids))) onClose(); }}>{submit}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

type Open = "edit" | "assign" | "note" | "resolve" | "close" | "reopen" | "link" | null;
function Detail({ id }: { id: string }) {
  const { lang, t, l } = useWords();
  const me = useOfficer();
  const { nameOf, officers } = useLive();
  const [open, setOpen] = useState<Open>(null);
  const act = useAction();
  const found = useLoad(`incident:${id}`, (signal) => incidents.get(id, signal));
  const history = useLoad(`incident-history:${id}`, (signal) => incidents.history(id, signal));
  const refresh = () => { found.reload(); history.reload(); };
  useRefreshOnReconnect(refresh);
  useLiveEvent((e) => {
    if (e.type.startsWith("incident.") && e.incidentId === id) refresh();
    if (e.type.startsWith("alert.") && found.data?.alerts.some((a) => a.alertId === e.alertId)) found.reload();
  });
  const back = <Button asChild variant="ghost" size="sm" className="mb-2"><Link href="/incidents"><ArrowLeft />{t("All incidents")}</Link></Button>;
  if (!found.data) return <>{back}{found.error ? <ErrorNote error={found.error} retry={found.reload} /> : <Panel flush><Loading rows={6} /></Panel>}</>;
  const i = found.data;
  const rules = incidentRules(i, me);
  const change = async (action: () => Promise<unknown>) => { try { await action(); } finally { refresh(); } };
  const close = () => setOpen(null);
  const ask = { onClose: close };
  const reason = { name: "reason", label: t("Reason"), kind: "area" as const, hint: t("Kept in the incident's history.") };
  const button = (rule: Rule, label: Phrase, onClick: () => void, variant: "default" | "outline" = "outline") => rule.show && <Button variant={variant} disabled={Boolean(rule.blocked) || act.busy} title={rule.blocked ? t(rule.blocked) : undefined} onClick={onClick}>{t(label)}</Button>;
  return (
    <>
      {back}
      {open === "edit" && <Ask {...ask} title={t("Change the details")} submit={t("Save changes")} description={t("The earlier text stays in the history.")} fields={[{ name: "title", label: t("Title"), initial: i.title, max: 200 }, { name: "description", label: t("Description"), kind: "area", initial: i.description, max: 5000 }, { name: "category", label: t("Category"), kind: "select", initial: i.category, options: categories(l) }, { name: "severity", label: t("Severity"), kind: "select", initial: i.severity, options: severities(l) }]} onSubmit={(v) => change(() => incidents.update(id, v))} />}
      {open === "assign" && <Ask {...ask} title={t("Reassign this incident")} submit={t("Reassign")} description={t("Give it to another officer of this prison.")} fields={[{ name: "officer", label: t("Officer"), kind: "select", options: officers.map((o) => [o.officerId, `${o.name} (${l(words(o.role)).toLowerCase()})`] as const) }, { name: "note", label: t("Note"), kind: "area", optional: true }]} onSubmit={(v) => change(() => incidents.assign(id, v.officer!, v.note))} />}
      {open === "note" && <Ask {...ask} title={t("Add a remark")} submit={t("Add remark")} description={t("Remarks cannot be changed later.")} fields={[{ name: "note", label: t("Remark"), kind: "area" }]} onSubmit={(v) => change(() => incidents.note(id, v.note!))} />}
      {open === "resolve" && <Ask {...ask} title={t("Resolve this incident")} submit={t("Resolve")} description={t("The follow-up is finished. A supervisor can close or reopen it.")} fields={[reason]} onSubmit={(v) => change(() => incidents.move(id, "resolved", v.reason))} />}
      {open === "close" && <Ask {...ask} title={t("Close this incident")} submit={t("Close incident")} description={t("A closed incident cannot be changed or reopened.")} fields={[reason]} onSubmit={(v) => change(() => incidents.move(id, "closed", v.reason))} />}
      {open === "reopen" && <Ask {...ask} title={t("Reopen this incident")} submit={t("Reopen")} description={t("It goes back to in progress.")} fields={[reason]} onSubmit={(v) => change(() => incidents.move(id, "in_progress", v.reason))} />}
      {open === "link" && <PickAlerts title={t("Add alerts")} submit={t("Add to incident")} exclude={i.alerts.map((a) => a.alertId)} onClose={close} onPick={(ids) => change(() => incidents.link(id, ids))} />}
      <div className="space-y-4">
        <Panel>
          <div className="flex flex-wrap items-center gap-2"><SeverityTag severity={i.severity} /><StatusTag incident status={i.status} /></div>
          <h1 className="mt-2 text-2xl font-semibold break-words">{i.title}</h1>
          <p className="mt-2 max-w-[70ch] break-words whitespace-pre-wrap">{i.description}</p>
          <div className="mt-4 flex flex-wrap gap-2 border-t pt-4">
            {button(rules.start, "Start work", () => void act.run(() => change(() => incidents.move(id, "in_progress"))), "default")}
            {button(rules.resolve, "Resolve", () => setOpen("resolve"), i.status === "in_progress" ? "default" : "outline")}
            {button(rules.reopen, "Reopen", () => setOpen("reopen"))}
            {button(rules.close, "Close", () => setOpen("close"))}
            {button(rules.edit, "Add remark", () => setOpen("note"))}
            {button(rules.edit, "Change details", () => setOpen("edit"))}
            {button(rules.assign, "Reassign", () => setOpen("assign"))}
            {i.status === "closed" && <p className="text-sm text-muted-foreground">{t("This incident is closed and cannot be changed.")}</p>}
          </div>
          {(rules.edit.blocked || rules.close.blocked) && <p className="mt-2 text-sm text-muted-foreground">{t(rules.edit.blocked ?? "Closing, reopening and reassigning are for supervisors.")}</p>}
          {act.error && <ErrorNote className="mt-3" error={act.error} />}
        </Panel>
        <Panel><Facts items={[[t("Category"), l(categoryShort(i.category))], [t("Assigned to"), nameOf(i.assignedTo)], [t("Opened by"), nameOf(i.createdBy)], [t("Opened"), when(i.createdAt, lang)], ...(i.closureReason ? [[t("Reason given"), i.closureReason] as [string, string]] : []), [t("Calls"), <span key="c" className="flex flex-wrap gap-2">{i.callIds.map((c) => <TextLink key={c} href={`/transcripts?id=${c}`}>{shortId(c)}</TextLink>)}</span>]]} /></Panel>
        <Panel title={t("Linked alerts")} flush actions={button(rules.edit, "Add alerts", () => setOpen("link"))}><AlertTable alerts={i.alerts} /></Panel>
        <Panel title={t("Timeline")}>{history.error ? <ErrorNote error={history.error} retry={history.reload} /> : history.data ? <Timeline entries={history.data.history} subject="incident" nameOf={nameOf} /> : <Loading rows={2} />}</Panel>
      </div>
    </>
  );
}
