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
import { ACTIONS, shortId, when, words } from "@/lib/format";
import { Said, T, useWords } from "@/lib/language";
import { useOfficer } from "@/lib/session";
import { useLoad, usePages } from "@/lib/use-load";

export default function AuditPage() {
  const { t } = useWords();
  const auditor = useOfficer().role === "auditor";
  return (
    <>
      <title>{`${t("Audit log")} · VIGILVOICE`}</title>
      <PageHeader title={t("Audit log")}>{auditor ? t("Who did what, and when. It can only be read. Opening it is recorded too.") : t("What officers did to alerts and incidents. The full audit log is for auditors.")}</PageHeader>
      <div className="space-y-4">{auditor && <Entries />}<Activity auditor={auditor} /></div>
    </>
  );
}

const ACTS = ["acknowledged", "assigned", "review_started", "evidence_viewed", "note", "escalated", "resolved", "dismissed", "created", "status_changed", "updated"];
function Activity({ auditor }: { auditor: boolean }) {
  const { t, l } = useWords();
  const [f, setF] = useState({ about: "", by: "", action: "", from: "", to: "" });
  const set = (k: keyof typeof f) => (v: string) => setF({ ...f, [k]: v });
  const [people, setPeople] = useState<[string, string][]>([]);
  const list = usePages(`activity:${JSON.stringify(f)}`, async (cursor, signal) => {
    const r = await dashboard.activity({ ...f, offset: cursor, limit: 50 }, signal);
    setPeople(r.officers.map((o) => [o.officerId, o.name]));
    return { items: r.activity, nextCursor: r.nextOffset === null ? null : String(r.nextOffset) };
  });
  return (
    <Panel title={t("Decisions and remarks")} note={t("Every officer action on an alert or an incident, newest first.")} flush>
      <div className="flex flex-wrap items-end gap-3 border-b p-4">
        <Select label={t("About")} value={f.about} onChange={set("about")} options={[["", t("Alerts and incidents")], ["alert", t("Alerts")], ["incident", t("Incidents")]]} />
        <Select label={t("Action")} value={f.action} onChange={set("action")} options={[["", t("Any action")], ...ACTS.map((a) => [a, l(ACTIONS[a] ?? words(a))] as const)]} />
        <Select label={t("Officer")} value={f.by} onChange={set("by")} options={[["", t("Any officer")], ...people]} />
        <DateField label={t("From")} value={f.from} onChange={set("from")} max={f.to || undefined} /><DateField label={t("To")} value={f.to} onChange={set("to")} />
      </div>
      {list.error && <div className="p-4"><ErrorNote error={list.error} retry={list.reload} /></div>}
      {list.loading ? <Loading /> : list.items && (list.items.length ? <ActivityList acts={list.items} plain={auditor} /> : <Empty title={t("No actions to show")}>{t("Officer actions appear here once an alert is taken up.")}</Empty>)}
      {list.hasMore && <div className="border-t p-3 text-center"><Button variant="outline" onClick={list.more}>{t("Load older actions")}</Button></div>}
    </Panel>
  );
}

const about = (e: AuditEntry, l: (x: string) => string) => { const [kind, number] = e.object.split(":"); return number && number.length === 36 ? <>{l(words(kind!))} <span className="font-mono text-sm" title={number}>{shortId(number)}</span></> : e.object; };
const said = (v: unknown): string => Array.isArray(v) ? (v.length > 3 ? `${v.length} items` : v.map(said).join(", ")) : v !== null && typeof v === "object" ? JSON.stringify(v) : String(v);
function Entries() {
  const { lang, t, l } = useWords();
  const [f, setF] = useState({ action: "", about: "", by: "", from: "", to: "" });
  const [sent, setSent] = useState(f);
  const set = (k: keyof typeof f) => (v: string) => setF({ ...f, [k]: v });
  const list = usePages(`audit:${JSON.stringify(sent)}`, async (cursor, signal) => {
    const r = await dashboard.audit({ ...sent, before: cursor, limit: 50 }, signal);
    return { items: r.entries, nextCursor: r.nextBefore === null ? null : String(r.nextBefore) };
  });
  const newest = useLoad("newest", async (signal) => (await dashboard.audit({ limit: 1 }, signal)).newest);
  if (list.error?.code === "needs_migration") return <Unavailable title={t("The full audit log cannot be read here yet")}><Said>{list.error.message}</Said> {t("Entries are still being written and kept. Officer decisions are listed below.")}</Unavailable>;
  return (
    <Panel title={t("All entries")} note={t("For this prison. Refused sign-ins with an unknown staff number belong to no prison and are not listed.")} flush>
      <form className="flex flex-wrap items-end gap-3 border-b p-4" onSubmit={(e) => { e.preventDefault(); setSent(Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.trim()])) as typeof f); }}>
        <Labelled label={t("Action")}><Input className="w-44 bg-card font-mono text-sm" maxLength={60} placeholder="report_export" value={f.action} onChange={(e) => set("action")(e.target.value)} /></Labelled>
        <Labelled label={t("About")}><Input className="w-56 bg-card font-mono text-sm" maxLength={80} placeholder={t("call:full number")} value={f.about} onChange={(e) => set("about")(e.target.value)} /></Labelled>
        <Labelled label={t("Staff number")}><Input className="w-44 bg-card font-mono text-sm" maxLength={80} value={f.by} onChange={(e) => set("by")(e.target.value)} /></Labelled>
        <DateField label={t("From")} value={f.from} onChange={set("from")} max={f.to || undefined} /><DateField label={t("To")} value={f.to} onChange={set("to")} />
        <Button type="submit" variant="outline">{t("Apply filters")}</Button>
      </form>
      {list.error && <div className="p-4"><ErrorNote error={list.error} retry={list.reload} /></div>}
      {list.loading ? <Loading /> : list.items && (!list.items.length ? <Empty title={t("No entry matches")}>{t("The action and record must match exactly.")}</Empty> : (
        <Table className="[&_td]:align-top [&_td]:whitespace-normal [&_th]:whitespace-normal">
          <TableHeader><TableRow><TableHead className="pl-4">{t("Number")}</TableHead><TableHead>{t("Time")}</TableHead><TableHead className="max-md:hidden">{t("Actor")}</TableHead><TableHead>{t("Action")}</TableHead><TableHead className="max-lg:hidden">{t("About")}</TableHead><TableHead className="pr-4 max-lg:hidden">{t("Detail")}</TableHead></TableRow></TableHeader>
          <TableBody>{list.items.map((e) => {
            const actor = e.actorName ? `${e.actorName} (${e.staffNo})` : l(words(e.actor.replace(":", ": ")));
            const detail = Object.entries(e.detail).filter(([, v]) => v !== null && v !== "" && !(Array.isArray(v) && !v.length)).map(([k, v]) => `${k}: ${said(v)}`).join("; ") || "–";
            return (
            <TableRow key={e.seq}>
              <TableCell className="pl-4 tabular-nums">{e.seq}</TableCell><TableCell className="min-w-24">{when(e.at, lang)}</TableCell>
              <TableCell className="min-w-32 wrap-anywhere max-md:hidden" title={e.actor}>{actor}</TableCell>
              <TableCell className="min-w-36 wrap-anywhere"><span className="font-mono text-sm">{e.action}</span>
                {/* On a narrow screen, what the hidden columns say. */}
                <span className="block text-sm md:hidden">{actor}</span>
                <span className="block text-sm lg:hidden">{about(e, l)}</span><span className="block text-sm text-muted-foreground lg:hidden">{detail}</span></TableCell>
              <TableCell className="min-w-32 wrap-anywhere max-lg:hidden">{about(e, l)}</TableCell>
              <TableCell className="min-w-56 pr-4 text-sm wrap-anywhere text-muted-foreground max-lg:hidden">{detail}</TableCell>
            </TableRow>);
          })}</TableBody>
        </Table>))}
      {list.hasMore && <div className="border-t p-3 text-center"><Button variant="outline" onClick={list.more}>{t("Load older entries")}</Button></div>}
      <p className="border-t px-4 py-3 text-sm break-words text-muted-foreground"><T p="Each entry holds the hash of the one before. An operator checks the whole chain on the server with {command}; this page does not check it." v={{ command: <code>python -m vigilvoice.verify_audit</code> }} />{newest.data && <> {t("Newest entry of the whole log: {n}", { n: newest.data.seq })}, <span className="font-mono text-xs break-all">{newest.data.hash}</span></>}</p>
    </Panel>
  );
}
