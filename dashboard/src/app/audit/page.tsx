"use client";
import { useState } from "react";
import { ActivityList } from "@/components/activity";
import { Empty, ErrorNote, Labelled, Loading, PageHeader, Panel, Select, Unavailable } from "@/components/bits";
import { DateField } from "@/components/open-call";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { dashboard } from "@/lib/api/endpoints";
import type { AuditEntry } from "@/lib/api/types";
import { shortId, when, words } from "@/lib/format";
import { useOfficer } from "@/lib/session";
import { useLoad, usePages } from "@/lib/use-load";

export default function AuditPage() {
  const auditor = useOfficer().role === "auditor";
  return (
    <>
      <title>Audit log · VIGILVOICE</title>
      <PageHeader title="Audit log">{auditor ? "Who did what, and when. It can only be read. Opening it is recorded too." : "What officers did to alerts and incidents. The full audit log is for auditors."}</PageHeader>
      <div className="space-y-4">{auditor && <Entries />}<Activity auditor={auditor} /></div>
    </>
  );
}

const ACTS = ["acknowledged", "assigned", "review_started", "evidence_viewed", "note", "escalated", "resolved", "dismissed", "created", "status_changed", "updated"];
function Activity({ auditor }: { auditor: boolean }) {
  const [f, setF] = useState({ about: "", by: "", action: "", from: "", to: "" });
  const set = (k: keyof typeof f) => (v: string) => setF({ ...f, [k]: v });
  const [people, setPeople] = useState<[string, string][]>([]);
  const list = usePages(`activity:${JSON.stringify(f)}`, async (cursor, signal) => {
    const r = await dashboard.activity({ ...f, offset: cursor, limit: 50 }, signal);
    setPeople(r.officers.map((o) => [o.officerId, o.name]));
    return { items: r.activity, nextCursor: r.nextOffset === null ? null : String(r.nextOffset) };
  });
  return (
    <Panel title="Decisions and remarks" note="Every officer action on an alert or an incident, newest first." flush>
      <div className="flex flex-wrap items-end gap-3 border-b p-4">
        <Select label="About" value={f.about} onChange={set("about")} options={[["", "Alerts and incidents"], ["alert", "Alerts"], ["incident", "Incidents"]]} />
        <Select label="Action" value={f.action} onChange={set("action")} options={[["", "Any action"], ...ACTS.map((a) => [a, words(a)] as const)]} />
        <Select label="Officer" value={f.by} onChange={set("by")} options={[["", "Any officer"], ...people]} />
        <DateField label="From" value={f.from} onChange={set("from")} max={f.to || undefined} /><DateField label="To" value={f.to} onChange={set("to")} />
      </div>
      {list.error && <div className="p-4"><ErrorNote error={list.error} retry={list.reload} /></div>}
      {list.loading ? <Loading /> : list.items && (list.items.length ? <ActivityList acts={list.items} plain={auditor} /> : <Empty title="No actions to show">Officer actions appear here once an alert is taken up.</Empty>)}
      {list.hasMore && <div className="border-t p-3 text-center"><Button variant="outline" onClick={list.more}>Load older actions</Button></div>}
    </Panel>
  );
}

const about = (e: AuditEntry) => { const [kind, number] = e.object.split(":"); return number && number.length === 36 ? <>{words(kind!)} <span className="font-mono text-sm" title={number}>{shortId(number)}</span></> : e.object; };
const said = (v: unknown): string => Array.isArray(v) ? (v.length > 3 ? `${v.length} items` : v.map(said).join(", ")) : v !== null && typeof v === "object" ? JSON.stringify(v) : String(v);
function Entries() {
  const [f, setF] = useState({ action: "", about: "", by: "", from: "", to: "" });
  const [sent, setSent] = useState(f);
  const set = (k: keyof typeof f) => (v: string) => setF({ ...f, [k]: v });
  const list = usePages(`audit:${JSON.stringify(sent)}`, async (cursor, signal) => {
    const r = await dashboard.audit({ ...sent, before: cursor, limit: 50 }, signal);
    return { items: r.entries, nextCursor: r.nextBefore === null ? null : String(r.nextBefore) };
  });
  const newest = useLoad("newest", async (signal) => (await dashboard.audit({ limit: 1 }, signal)).newest);
  if (list.error?.code === "needs_migration") return <Unavailable title="The full audit log cannot be read here yet">{list.error.message} Entries are still being written and kept. Officer decisions are listed below.</Unavailable>;
  return (
    <Panel title="All entries" note="For this prison. Refused sign-ins with an unknown staff number belong to no prison and are not listed." flush>
      <form className="flex flex-wrap items-end gap-3 border-b p-4" onSubmit={(e) => { e.preventDefault(); setSent(Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.trim()])) as typeof f); }}>
        <Labelled label="Action"><Input className="w-44 bg-card font-mono text-sm" maxLength={60} placeholder="report_export" value={f.action} onChange={(e) => set("action")(e.target.value)} /></Labelled>
        <Labelled label="About"><Input className="w-56 bg-card font-mono text-sm" maxLength={80} placeholder="call:full number" value={f.about} onChange={(e) => set("about")(e.target.value)} /></Labelled>
        <Labelled label="Staff number"><Input className="w-44 bg-card font-mono text-sm" maxLength={80} value={f.by} onChange={(e) => set("by")(e.target.value)} /></Labelled>
        <DateField label="From" value={f.from} onChange={set("from")} max={f.to || undefined} /><DateField label="To" value={f.to} onChange={set("to")} />
        <Button type="submit" variant="outline">Apply filters</Button>
      </form>
      {list.error && <div className="p-4"><ErrorNote error={list.error} retry={list.reload} /></div>}
      {list.loading ? <Loading /> : list.items && (!list.items.length ? <Empty title="No entry matches">The action and record must match exactly.</Empty> : (
        <Table>
          <TableHeader><TableRow><TableHead className="pl-4">Number</TableHead><TableHead>Time</TableHead><TableHead>Actor</TableHead><TableHead>Action</TableHead><TableHead>About</TableHead><TableHead className="pr-4">Detail</TableHead></TableRow></TableHeader>
          <TableBody>{list.items.map((e) => (
            <TableRow key={e.seq}>
              <TableCell className="pl-4 tabular-nums">{e.seq}</TableCell><TableCell>{when(e.at)}</TableCell>
              <TableCell title={e.actor}>{e.actorName ? `${e.actorName} (${e.staffNo})` : words(e.actor.replace(":", ": "))}</TableCell>
              <TableCell className="font-mono text-sm">{e.action}</TableCell><TableCell>{about(e)}</TableCell>
              <TableCell className="min-w-56 pr-4 text-sm break-words whitespace-normal text-muted-foreground">{Object.entries(e.detail).filter(([, v]) => v !== null && v !== "" && !(Array.isArray(v) && !v.length)).map(([k, v]) => `${k}: ${said(v)}`).join("; ") || "–"}</TableCell>
            </TableRow>))}</TableBody>
        </Table>))}
      {list.hasMore && <div className="border-t p-3 text-center"><Button variant="outline" onClick={list.more}>Load older entries</Button></div>}
      <p className="border-t px-4 py-3 text-sm break-words text-muted-foreground">Each entry holds the hash of the one before. An operator checks the whole chain on the server with <code>python -m vigilvoice.verify_audit</code>; this page does not check it.{newest.data && <> Newest entry of the whole log: {newest.data.seq}, <span className="font-mono text-xs break-all">{newest.data.hash}</span></>}</p>
    </Panel>
  );
}
