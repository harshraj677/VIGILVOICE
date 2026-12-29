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
import { ago, categoryLabel, categoryShort, incidentStatusLabel, position, severityLabel, shortId, when } from "@/lib/format";
import { useLive, useLiveEvent, useRefreshOnReconnect } from "@/lib/live";
import { incidentRules, type Rule } from "@/lib/rules";
import { useOfficer } from "@/lib/session";
import { useAction, useLoad, usePages } from "@/lib/use-load";

export default function Incidents() {
  const id = useSearchParams().get("id");
  return (
    <>
      <title>Incidents · VIGILVOICE</title>
      {id ? <Detail key={id} id={id} /> : <List />}
    </>
  );
}

const CATEGORIES = [...FINDING_CATEGORIES, "help_request", "other"].map((c) => [c, categoryShort(c)] as const);
const SEVERITY = SEVERITIES.map((s) => [s, severityLabel(s)] as const);

function List() {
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
      <PageHeader title="Incidents" actions={<Button onClick={() => setPicking(true)}><Plus />Open an incident</Button>}>Follow-up that an officer opened from one or more alerts. The system never opens one by itself.</PageHeader>
      {picking && <PickAlerts title="Choose alerts for the incident" submit="Continue" exclude={[]} onClose={() => setPicking(false)} onPick={async (ids) => { setChosen(ids); }} />}
      {chosen && !picking && <NewIncident alertIds={chosen} suggested="" onClose={() => setChosen(null)} onCreated={(i) => router.push(`/incidents?id=${i}`)} />}
      <Panel flush>
        <div className="grid grid-cols-2 gap-3 border-b p-4 md:grid-cols-4">
          <Select label="Status" value={status} onChange={setStatus} options={[["active", "Open or in progress"], ["", "All"], ...INCIDENT_STATUSES.map((s) => [s, incidentStatusLabel(s)] as const)]} />
          <Select label="Severity" value={severity} onChange={setSeverity} options={[["", "All"], ...SEVERITY]} />
          <Select label="Category" value={category} onChange={setCategory} options={[["", "All"], ...CATEGORIES]} />
          <Select label="Officer" value={owner} onChange={setOwner} options={[["", "Anyone"], ["me", "Me"]]} />
        </div>
        {list.error && <div className="p-4"><ErrorNote error={list.error} retry={list.reload} /></div>}
        {list.loading ? <Loading /> : list.items && !list.items.length ? <Empty title="No incidents here">{status === "active" ? "No follow-up is open. Take up an alert first, then open an incident from it." : "No incident matches these filters."}</Empty> : list.items && (
          <Table>
            <TableHeader><TableRow><TableHead className="pl-4">Incident</TableHead><TableHead>Severity</TableHead><TableHead>Status</TableHead><TableHead>Category</TableHead><TableHead>Officer</TableHead><TableHead className="pr-4">Changed</TableHead></TableRow></TableHeader>
            <TableBody>{list.items.map((i) => (
              <TableRow key={i.incidentId}>
                <TableCell className="max-w-80 pl-4 whitespace-normal"><TextLink href={`/incidents?id=${i.incidentId}`}>{i.title}</TextLink></TableCell>
                <TableCell><SeverityTag severity={i.severity} /></TableCell><TableCell><StatusTag incident status={i.status} /></TableCell>
                <TableCell>{categoryShort(i.category)}</TableCell><TableCell>{nameOf(i.assignedTo)}</TableCell><TableCell className="pr-4 text-muted-foreground" title={when(i.updatedAt)}>{ago(i.updatedAt)}</TableCell>
              </TableRow>))}</TableBody>
          </Table>
        )}
        {list.hasMore && <div className="border-t p-3 text-center"><Button variant="outline" onClick={list.more}>Load more</Button></div>}
      </Panel>
    </>
  );
}

/** Alerts that may join an incident: taken up by an officer and not dismissed. */
function PickAlerts({ title, submit, exclude, onPick, onClose }: { title: string; submit: string; exclude: string[]; onPick: (ids: string[]) => Promise<void>; onClose: () => void }) {
  const [ids, setIds] = useState<string[]>([]);
  const { busy, error, run } = useAction();
  const found = useLoad("linkable", (signal) => alerts.list({ status: ["acknowledged", "under_review", "escalated", "resolved"], limit: 100 }, signal));
  const rows = found.data?.alerts.filter((a) => !exclude.includes(a.alertId));
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="bg-card">
        <DialogHeader><DialogTitle>{title}</DialogTitle><DialogDescription>Only alerts that an officer has taken up can join. New and dismissed alerts are not listed.</DialogDescription></DialogHeader>
        {found.error && <ErrorNote error={found.error} retry={found.reload} />}
        {found.loading ? <Loading rows={3} /> : !rows?.length ? !found.error && <Empty title="No alert can be added">Acknowledge an alert first.</Empty> : (
          <ul className="max-h-80 divide-y overflow-y-auto rounded-md border">{rows.map((a) => (
            <li key={a.alertId}><label className="flex cursor-pointer items-center gap-3 px-3 py-2 hover:bg-accent/60">
              <Checkbox checked={ids.includes(a.alertId)} onCheckedChange={(on) => setIds((x) => (on ? [...x, a.alertId] : x.filter((v) => v !== a.alertId)))} />
              <SeverityTag severity={a.severity} /><span className="min-w-0 flex-1 text-sm">{categoryLabel(a.category)}<span className="block text-muted-foreground">Call {shortId(a.callId)} at {position(a.startMs)}, {ago(a.createdAt)}</span></span>
            </label></li>))}</ul>
        )}
        {error && <ErrorNote error={error} />}
        <DialogFooter><Button variant="outline" onClick={onClose}>Cancel</Button><Button disabled={!ids.length || ids.length > 50 || busy} onClick={async () => { if (await run(() => onPick(ids))) onClose(); }}>{submit}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

type Open = "edit" | "assign" | "note" | "resolve" | "close" | "reopen" | "link" | null;
function Detail({ id }: { id: string }) {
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
  const back = <Button asChild variant="ghost" size="sm" className="mb-2"><Link href="/incidents"><ArrowLeft />All incidents</Link></Button>;
  if (!found.data) return <>{back}{found.error ? <ErrorNote error={found.error} retry={found.reload} /> : <Panel flush><Loading rows={6} /></Panel>}</>;
  const i = found.data;
  const rules = incidentRules(i, me);
  const change = async (action: () => Promise<unknown>) => { try { await action(); } finally { refresh(); } };
  const close = () => setOpen(null);
  const ask = { onClose: close };
  const reason = { name: "reason", label: "Reason", kind: "area" as const, hint: "Kept in the incident's history." };
  const button = (rule: Rule, label: string, onClick: () => void, variant: "default" | "outline" = "outline") => rule.show && <Button variant={variant} disabled={Boolean(rule.blocked) || act.busy} title={rule.blocked ?? undefined} onClick={onClick}>{label}</Button>;
  return (
    <>
      {back}
      {open === "edit" && <Ask {...ask} title="Change the details" submit="Save changes" description="The earlier text stays in the history." fields={[{ name: "title", label: "Title", initial: i.title, max: 200 }, { name: "description", label: "Description", kind: "area", initial: i.description, max: 5000 }, { name: "category", label: "Category", kind: "select", initial: i.category, options: CATEGORIES }, { name: "severity", label: "Severity", kind: "select", initial: i.severity, options: SEVERITY }]} onSubmit={(v) => change(() => incidents.update(id, v))} />}
      {open === "assign" && <Ask {...ask} title="Reassign this incident" submit="Reassign" description="Give it to another officer of this prison." fields={[{ name: "officer", label: "Officer", kind: "select", options: officers.map((o) => [o.officerId, `${o.name} (${o.role})`] as const) }, { name: "note", label: "Note", kind: "area", optional: true }]} onSubmit={(v) => change(() => incidents.assign(id, v.officer!, v.note))} />}
      {open === "note" && <Ask {...ask} title="Add a remark" submit="Add remark" description="Remarks cannot be changed later." fields={[{ name: "note", label: "Remark", kind: "area" }]} onSubmit={(v) => change(() => incidents.note(id, v.note!))} />}
      {open === "resolve" && <Ask {...ask} title="Resolve this incident" submit="Resolve" description="The follow-up is finished. A supervisor can close or reopen it." fields={[reason]} onSubmit={(v) => change(() => incidents.move(id, "resolved", v.reason))} />}
      {open === "close" && <Ask {...ask} title="Close this incident" submit="Close incident" description="A closed incident cannot be changed or reopened." fields={[reason]} onSubmit={(v) => change(() => incidents.move(id, "closed", v.reason))} />}
      {open === "reopen" && <Ask {...ask} title="Reopen this incident" submit="Reopen" description="It goes back to in progress." fields={[reason]} onSubmit={(v) => change(() => incidents.move(id, "in_progress", v.reason))} />}
      {open === "link" && <PickAlerts title="Add alerts" submit="Add to incident" exclude={i.alerts.map((a) => a.alertId)} onClose={close} onPick={(ids) => change(() => incidents.link(id, ids))} />}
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
            {i.status === "closed" && <p className="text-sm text-muted-foreground">This incident is closed and cannot be changed.</p>}
          </div>
          {(rules.edit.blocked || rules.close.blocked) && <p className="mt-2 text-sm text-muted-foreground">{rules.edit.blocked ?? "Closing, reopening and reassigning are for supervisors."}</p>}
          {act.error && <ErrorNote className="mt-3" error={act.error} />}
        </Panel>
        <Panel><Facts items={[["Category", categoryShort(i.category)], ["Assigned to", nameOf(i.assignedTo)], ["Opened by", nameOf(i.createdBy)], ["Opened", when(i.createdAt)], ...(i.closureReason ? [["Reason given", i.closureReason] as [string, string]] : []), ["Calls", <span key="c" className="flex flex-wrap gap-2">{i.callIds.map((c) => <TextLink key={c} href={`/transcripts?id=${c}`}>{shortId(c)}</TextLink>)}</span>]]} /></Panel>
        <Panel title="Linked alerts" flush actions={button(rules.edit, "Add alerts", () => setOpen("link"))}><AlertTable alerts={i.alerts} /></Panel>
        <Panel title="Timeline">{history.error ? <ErrorNote error={history.error} retry={history.reload} /> : history.data ? <Timeline entries={history.data.history} subject="incident" nameOf={nameOf} /> : <Loading rows={2} />}</Panel>
      </div>
    </>
  );
}
