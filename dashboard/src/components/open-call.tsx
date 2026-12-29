"use client";
import Link from "next/link";
import { useDeferredValue, useEffect, useState } from "react";
import { Empty, ErrorNote, Labelled, Loading, Panel, Select } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { dashboard } from "@/lib/api/endpoints";
import { FINDING_CATEGORIES } from "@/lib/api/types";
import { useUploads } from "@/lib/calls";
import { callStatusLabel, categoryShort, languageLabel, position, shortId, when, words } from "@/lib/format";
import { useLiveEvent, useRefreshOnReconnect } from "@/lib/live";
import { usePages } from "@/lib/use-load";
import { useWords } from "@/lib/language";

export interface Filters { source: string; language: string; from: string; to: string }
export const NO_FILTERS: Filters = { source: "", language: "", from: "", to: "" };
export function DateField({ label, value, onChange, max }: { label: string; value: string; onChange: (v: string) => void; max?: string }) {
  return <Labelled label={label}><Input type="date" className="w-40 bg-card" value={value} max={max} onChange={(e) => onChange(e.target.value)} /></Labelled>;
}
export function CallFilters({ value, onChange, languages, fixedSource }: { value: Filters; onChange: (f: Filters) => void; languages: string[]; fixedSource?: boolean }) {
  const { lang, t } = useWords();
  const set = (k: keyof Filters) => (v: string) => onChange({ ...value, [k]: v });
  return (
    <>
      {!fixedSource && <Select label={t("Source")} value={value.source} onChange={set("source")} options={[["", t("All calls")], ["live", t("Live calls")], ["upload", t("Recordings")]]} />}
      <Select label={t("Language")} value={value.language} onChange={set("language")} options={[["", t("Any language")], ...languages.map((l) => [l, languageLabel(l, lang)] as const)]} />
      <DateField label={t("From")} value={value.from} onChange={set("from")} max={value.to || undefined} />
      <DateField label={t("To")} value={value.to} onChange={set("to")} />
    </>
  );
}

const STATUSES = ["queued", "transcribing", "analysing", "complete", "partial", "failed"];
/** Every stored call of this prison, read from the backend. */
export function StoredCalls({ page }: { page: "/transcripts" | "/player" | "/recordings" }) {
  const { lang, t, l } = useWords();
  const { uploads } = useUploads();
  const names = new Map(uploads.map((u) => [u.callId, u.name]));
  const only = page === "/transcripts" ? "" : "upload";
  const [filters, setFilters] = useState<Filters>({ ...NO_FILTERS, source: only });
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const asked = useDeferredValue(q.trim());
  const [category, setCategory] = useState("");
  const [waiting, setWaiting] = useState("");
  const [languages, setLanguages] = useState<string[]>([]);
  const query = { ...filters, status, q: asked, category, waiting, limit: 50 };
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
  const filtered = Boolean(status || q || category || waiting || filters.language || filters.from || filters.to || filters.source !== only);
  return (
    <Panel title={page === "/transcripts" ? t("Calls") : t("Recordings")} note={t("Stored for this prison, newest first by the date of the call. Dates are India time.")} flush>
      <div className="flex flex-wrap items-end gap-3 border-b p-4">
        <Labelled label={t("Call number, file name or authority")}><Input type="search" placeholder={t("e.g. 3f2a9c or Ravi")} maxLength={100} className="w-64 bg-card" value={q} onChange={(e) => setQ(e.target.value)} /></Labelled>
        <CallFilters value={filters} onChange={setFilters} languages={languages} fixedSource={only !== ""} />
        <Select label={t("Status")} value={status} onChange={setStatus} options={[["", t("Any status")], ...STATUSES.map((s) => [s, l(callStatusLabel(s))] as const)]} />
        <Select label={t("Alerts")} value={waiting} onChange={setWaiting} options={[["", t("Any")], ["true", t("Waiting for an officer")]]} />
        <Select label={t("Category")} value={category} onChange={setCategory} options={[["", t("Any category")], ...FINDING_CATEGORIES.map((c) => [c, l(categoryShort(c))] as const)]} />
        {filtered && <Button variant="ghost" onClick={() => { setFilters({ ...NO_FILTERS, source: only }); setStatus(""); setQ(""); setCategory(""); setWaiting(""); }}>{t("Clear")}</Button>}
      </div>
      {list.error && <div className="p-4"><ErrorNote error={list.error} retry={reload} /></div>}
      {list.loading ? <Loading /> : list.items && (!list.items.length ? <Empty title={filtered ? t("No call matches") : t("No calls are stored yet")}>{filtered ? t("Change or clear the filters.") : page === "/transcripts" ? t("Calls appear here once they are uploaded or go live.") : t("Recordings appear here once they are uploaded.")}</Empty> : (
        <div className="@container">
        <Table>
          <TableHeader><TableRow><TableHead className="pl-4">{t("Call")}</TableHead>{!only && <TableHead className="@max-3xl:hidden">{t("Source")}</TableHead>}<TableHead className="@max-md:hidden">{t("Date")}</TableHead><TableHead>{t("Status")}</TableHead><TableHead className="@max-3xl:hidden">{t("Languages")}</TableHead><TableHead className="text-right @max-3xl:hidden">{t("Length")}</TableHead><TableHead className="pr-4 text-right">{t("Alerts")}</TableHead></TableRow></TableHeader>
          <TableBody>{list.items.map((c) => {
            const source = !c.monitored ? t("Private, nothing kept") : c.source === "live" ? t("Live call") : t("Recording");
            const spokenIn = c.transcript?.languages.map((x) => languageLabel(x, lang)).join(", ");
            return (
            <TableRow key={c.callId} className="[&>td]:whitespace-normal">
              <TableCell className="pl-4">{c.monitored ? <Link href={`${page}?id=${c.callId}`} className="font-mono text-sm font-medium text-primary underline decoration-input underline-offset-3">{shortId(c.callId)}</Link> : <span className="font-mono text-sm">{shortId(c.callId)}</span>}
                {(c.fileName ?? names.get(c.callId)) && <span className="ml-2 break-all">{c.fileName ?? names.get(c.callId)}</span>}
                {/* Where the box is narrow, what the hidden columns say. */}
                <span className="block text-xs text-muted-foreground @md:hidden">{when(c.startedAt, lang)}</span>
                <span className="block text-xs text-muted-foreground @3xl:hidden">{[!only && source, spokenIn, c.durationMs && position(c.durationMs)].filter(Boolean).join(", ")}</span></TableCell>
              {!only && <TableCell className="@max-3xl:hidden">{source}</TableCell>}
              <TableCell className="@max-md:hidden">{when(c.startedAt, lang)}</TableCell>
              <TableCell className={c.status === "failed" ? "text-high" : ""}>{!c.monitored ? "–" : l(callStatusLabel(c.status))}{c.failure && `: ${l(words(c.failure)).toLowerCase()}`}</TableCell>
              <TableCell className="@max-3xl:hidden">{spokenIn || "–"}</TableCell>
              <TableCell className="text-right tabular-nums @max-3xl:hidden">{position(c.durationMs)}</TableCell>
              <TableCell className="pr-4 text-right tabular-nums">{c.alerts}{c.pendingAlerts > 0 && <span className="text-muted-foreground"> ({t("{n} open", { n: c.pendingAlerts })})</span>}</TableCell>
            </TableRow>);
          })}</TableBody>
        </Table>
        </div>
      ))}
      {list.hasMore && <div className="border-t p-3 text-center"><Button variant="outline" onClick={list.more}>{t("Load older calls")}</Button></div>}
    </Panel>
  );
}
