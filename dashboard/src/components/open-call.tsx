"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Empty, ErrorNote, Labelled, Loading, Panel, Select } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { dashboard } from "@/lib/api/endpoints";
import { useUploads } from "@/lib/calls";
import { callStatusLabel, languageLabel, position, shortId, when, words } from "@/lib/format";
import { useLiveEvent, useRefreshOnReconnect } from "@/lib/live";
import { usePages } from "@/lib/use-load";

export interface Filters { source: string; language: string; from: string; to: string }
export const NO_FILTERS: Filters = { source: "", language: "", from: "", to: "" };
export function DateField({ label, value, onChange, max }: { label: string; value: string; onChange: (v: string) => void; max?: string }) {
  return <Labelled label={label}><Input type="date" className="w-40 bg-card" value={value} max={max} onChange={(e) => onChange(e.target.value)} /></Labelled>;
}
export function CallFilters({ value, onChange, languages, fixedSource }: { value: Filters; onChange: (f: Filters) => void; languages: string[]; fixedSource?: boolean }) {
  const set = (k: keyof Filters) => (v: string) => onChange({ ...value, [k]: v });
  return (
    <>
      {!fixedSource && <Select label="Source" value={value.source} onChange={set("source")} options={[["", "All calls"], ["live", "Live calls"], ["upload", "Recordings"]]} />}
      <Select label="Language" value={value.language} onChange={set("language")} options={[["", "Any language"], ...languages.map((l) => [l, languageLabel(l)] as const)]} />
      <DateField label="From" value={value.from} onChange={set("from")} max={value.to || undefined} />
      <DateField label="To" value={value.to} onChange={set("to")} />
    </>
  );
}

const STATUSES = ["queued", "transcribing", "analysing", "complete", "partial", "failed"];
/** Every stored call of this prison, read from the backend. */
export function StoredCalls({ page }: { page: "/transcripts" | "/player" | "/recordings" }) {
  const { uploads } = useUploads();
  const names = new Map(uploads.map((u) => [u.callId, u.name]));
  const only = page === "/transcripts" ? "" : "upload";
  const [filters, setFilters] = useState<Filters>({ ...NO_FILTERS, source: only });
  const [status, setStatus] = useState("");
  const [number, setNumber] = useState("");
  const [languages, setLanguages] = useState<string[]>([]);
  const query = { ...filters, status, number: number.trim(), limit: 50 };
  const list = usePages(`calls:${page}:${JSON.stringify(query)}`, async (cursor, signal) => {
    const found = await dashboard.calls({ ...query, cursor }, signal);
    setLanguages(found.languages);
    return { items: found.calls, nextCursor: found.nextCursor };
  });
  const { reload } = list;
  useRefreshOnReconnect(reload);
  useLiveEvent((e) => { if (e.type.startsWith("alert.") || e.type === "session.ended") reload(); });
  const moving = list.items?.some((c) => ["queued", "transcribing", "analysing"].includes(c.status)) ?? false;
  useEffect(() => { if (!moving) return; const t = setInterval(reload, 8000); return () => clearInterval(t); }, [moving, reload]);
  const filtered = Boolean(status || number || filters.language || filters.from || filters.to || filters.source !== only);
  return (
    <Panel title={page === "/transcripts" ? "Calls" : "Recordings"} note="Stored for this prison, newest first by the date of the call. Dates are India time." flush>
      <div className="flex flex-wrap items-end gap-3 border-b p-4">
        <Labelled label="Call number"><Input type="search" placeholder="e.g. 3f2a9c" maxLength={36} className="w-40 bg-card font-mono text-sm" value={number} onChange={(e) => setNumber(e.target.value)} /></Labelled>
        <CallFilters value={filters} onChange={setFilters} languages={languages} fixedSource={only !== ""} />
        <Select label="Status" value={status} onChange={setStatus} options={[["", "Any status"], ...STATUSES.map((s) => [s, callStatusLabel(s)] as const)]} />
        {filtered && <Button variant="ghost" onClick={() => { setFilters({ ...NO_FILTERS, source: only }); setStatus(""); setNumber(""); }}>Clear</Button>}
      </div>
      {list.error && <div className="p-4"><ErrorNote error={list.error} retry={reload} /></div>}
      {list.loading ? <Loading /> : list.items && (!list.items.length ? <Empty title={filtered ? "No call matches" : "No calls are stored yet"}>{filtered ? "Change or clear the filters." : page === "/transcripts" ? "Calls appear here once they are uploaded or go live." : "Recordings appear here once they are uploaded."}</Empty> : (
        <Table>
          <TableHeader><TableRow><TableHead className="pl-4">Call</TableHead><TableHead>Source</TableHead><TableHead>Date</TableHead><TableHead>Status</TableHead><TableHead>Languages</TableHead><TableHead className="text-right">Length</TableHead><TableHead className="pr-4 text-right">Alerts</TableHead></TableRow></TableHeader>
          <TableBody>{list.items.map((c) => (
            <TableRow key={c.callId}>
              <TableCell className="pl-4">{c.monitored ? <Link href={`${page}?id=${c.callId}`} className="font-mono text-sm font-medium text-primary underline decoration-input underline-offset-3">{shortId(c.callId)}</Link> : <span className="font-mono text-sm">{shortId(c.callId)}</span>}
                {names.has(c.callId) && <span className="ml-2">{names.get(c.callId)}</span>}</TableCell>
              <TableCell>{!c.monitored ? "Private, nothing kept" : c.source === "live" ? "Live call" : "Recording"}</TableCell>
              <TableCell>{when(c.startedAt)}</TableCell>
              <TableCell className={c.status === "failed" ? "text-high" : ""}>{!c.monitored ? "–" : callStatusLabel(c.status)}{c.failure && `: ${words(c.failure).toLowerCase()}`}</TableCell>
              <TableCell>{c.transcript?.languages.map(languageLabel).join(", ") || "–"}</TableCell>
              <TableCell className="text-right tabular-nums">{position(c.durationMs)}</TableCell>
              <TableCell className="pr-4 text-right tabular-nums">{c.alerts}{c.pendingAlerts > 0 && <span className="text-muted-foreground"> ({c.pendingAlerts} open)</span>}</TableCell>
            </TableRow>))}</TableBody>
        </Table>
      ))}
      {list.hasMore && <div className="border-t p-3 text-center"><Button variant="outline" onClick={list.more}>Load older calls</Button></div>}
    </Panel>
  );
}
