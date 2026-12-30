"use client";
import { Search } from "lucide-react";
import { useState } from "react";
import { Busy, Empty, ErrorNote, Labelled, Panel, TextLink } from "@/components/bits";
import { CallFilters, NO_FILTERS, type Filters } from "@/components/open-call";
import { MachineNote, Marked } from "@/components/transcript";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { dashboard } from "@/lib/api/endpoints";
import type { Hit } from "@/lib/api/types";
import { position, shortId, sideLabel, when } from "@/lib/format";
import { useAction, useLoad } from "@/lib/use-load";
import { useWords } from "@/lib/language";

/** Searches only when asked, because each search is recorded in the audit log. */
export function CallSearch() {
  const { lang, t, l } = useWords();
  const [q, setQ] = useState("");
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [found, setFound] = useState<{ q: string; filters: Filters; hits: Hit[]; next: number | null } | null>(null);
  const languages = useLoad("languages", async (signal) => (await dashboard.calls({ limit: 1 }, signal)).languages);
  const { busy, error, run } = useAction();
  const look = (words: string, f: Filters, offset: number, before: Hit[]) => run(async () => {
    const r = await dashboard.search({ q: words, ...f, offset });
    setFound({ q: words, filters: f, hits: [...before, ...r.results], next: r.nextOffset });
  });
  return (
    <Panel title={t("Search all transcripts")} note={t("Finds these letters in this prison's transcripts, and a name written in English, Hindi or Kannada letters: Ravi, रवि, ರವಿ. Private calls have none. The audit log records that you searched, not the words.")} flush>
      <form className="flex flex-wrap items-end gap-3 border-b p-4" onSubmit={(e) => { e.preventDefault(); if (!busy && q.trim().length > 1) void look(q.trim(), filters, 0, []); }}>
        <Labelled label={t("Words")} className="min-w-52 flex-1"><Input type="search" maxLength={100} className="bg-card" value={q} onChange={(e) => setQ(e.target.value)} /></Labelled>
        <CallFilters value={filters} onChange={setFilters} languages={languages.data ?? []} />
        <Button type="submit" disabled={busy || q.trim().length < 2}>{busy ? <Busy /> : <Search />}{t("Search")}</Button>
      </form>
      {error && <div className="p-4"><ErrorNote error={error} /></div>}
      {found && (found.hits.length ? (
        <>
          <p role="status" className="px-4 pt-3 text-sm text-muted-foreground">{t(found.hits.length === 1 ? "{n} line has “{words}” or a name that sounds like it." : "{n} lines have “{words}” or a name that sounds like it.", { n: `${found.hits.length}${found.next !== null ? "+" : ""}`, words: found.q })}</p>
          <ul className="divide-y">{found.hits.map((h) => (
            <li key={h.segmentId} className="px-4 py-2.5">
              <p className="text-sm text-muted-foreground"><TextLink href={`/transcripts?id=${h.callId}`}><span className="font-mono">{shortId(h.callId)}</span></TextLink> {h.fileName && `${h.fileName}, `}{t(h.source === "live" ? "Live call" : "Recording")}, {when(h.startedAt, lang)}, {t("at {time}", { time: `${h.timing === "estimated" ? "≈ " : ""}${position(h.startMs)}` })}, {(h.speaker ?? l(sideLabel(h.channel))).toLowerCase()}{h.match === "sound" && `. ${t("Sounds like your words, so check that it is the same name")}`}</p>
              <p lang={h.language ?? undefined} className="break-words"><Marked text={h.text} find={found.q.toLowerCase()} marks={h.marks} /></p>
            </li>))}</ul>
          <div className="flex flex-wrap items-center gap-3 border-t px-4 py-3"><MachineNote />
            {found.next !== null && <Button variant="outline" size="sm" disabled={busy} onClick={() => look(found.q, found.filters, found.next!, found.hits)}>{t("Show more")}</Button>}</div>
        </>
      ) : <Empty title={t("No line contains these words")}>{t("The transcript may have misheard or skipped them, so this does not show that they were never said.")}</Empty>)}
    </Panel>
  );
}
