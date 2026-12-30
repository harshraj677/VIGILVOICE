"use client";
import { useState } from "react";
import { Ask, type Field } from "@/components/ask";
import { Empty, ErrorNote, Loading, Panel, SeverityTag } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { codeWords } from "@/lib/api/endpoints";
import type { CodeWord } from "@/lib/api/types";
import { when, words } from "@/lib/format";
import { useLive } from "@/lib/live";
import { useAction, useLoad } from "@/lib/use-load";

const LANGUAGES = [["hi-IN", "Hindi"], ["kn-IN", "Kannada"], ["en-IN", "English"], ["mixed", "Mixed"]] as const;
const language = (l: string) => LANGUAGES.find(([k]) => k === l)?.[1] ?? l;
const fields = (w?: CodeWord): Field[] => [
  { name: "phrase", label: "Word or phrase", max: 100, initial: w?.phrase },
  { name: "aliases", label: "Other spellings and scripts", kind: "area", optional: true, initial: w?.aliases.join("\n"), hint: "One on each line, for example the same words in Hindi, Kannada and English letters. Only what is listed is found." },
  { name: "language", label: "Language", kind: "select", options: LANGUAGES, initial: w?.language },
  { name: "meaning", label: "What it is known to mean", max: 200, initial: w?.meaning },
  { name: "severity", label: "Severity of its alert", kind: "select", options: [["low", "Low"], ["medium", "Medium"], ["high", "High"]], initial: w?.severity ?? "medium" },
];
const body = (v: Record<string, string>) => ({ phrase: v.phrase!, aliases: v.aliases!.split("\n").map((a) => a.trim()).filter(Boolean), language: v.language!, meaning: v.meaning!, severity: v.severity! });

export function CodeWords() {
  const list = useLoad("code-words", (signal) => codeWords.list(signal));
  const act = useAction();
  const [open, setOpen] = useState<CodeWord | "new" | null>(null);
  const [past, setPast] = useState<CodeWord | null>(null);
  const can = list.data?.canChange;
  const editing = open !== "new" && open ? open : undefined;
  return (
    <Panel title="Code words" note="Phrases this prison knows to be used as code. A match says that the words were said, not that they were meant as code." flush
      actions={can && <Button size="sm" onClick={() => setOpen("new")}>Add a code word</Button>}>
      {open && <Ask title={editing ? `Change “${editing.phrase}”` : "Add a code word"} submit={editing ? "Save changes" : "Add"} onClose={() => setOpen(null)} fields={fields(editing)}
        description="It applies to words said from now on. Your name and the change are kept."
        onSubmit={async (v) => { await (editing ? codeWords.update(editing.codeWordId, body(v)) : codeWords.create(body(v))); list.reload(); }} />}
      {past && <Past word={past} onClose={() => setPast(null)} />}
      {act.error && <div className="p-4"><ErrorNote error={act.error} /></div>}
      {list.error ? <div className="p-4"><ErrorNote error={list.error} retry={list.reload} /></div> : !list.data ? <Loading rows={2} /> : !list.data.codeWords.length ? <Empty title="No code word is listed">{can ? "Nothing is reported as a code word until one is added." : "A supervisor adds them."}</Empty> : (
        <Table><TableHeader><TableRow><TableHead className="pl-4">Phrase</TableHead><TableHead>Meaning</TableHead><TableHead>Alert</TableHead><TableHead>Last changed</TableHead><TableHead className="pr-4"><span className="sr-only">Change</span></TableHead></TableRow></TableHeader>
          <TableBody>{list.data.codeWords.map((w) => (
            <TableRow key={w.codeWordId} data-code-word={w.phrase} className={w.active ? "" : "text-muted-foreground"}>
              <TableCell className="pl-4 whitespace-normal"><span className="font-medium">{w.phrase}</span> ({language(w.language)}){!w.active && ", switched off"}{w.aliases.length > 0 && <span className="block text-sm text-muted-foreground">Also: {w.aliases.join(", ")}</span>}</TableCell>
              <TableCell className="whitespace-normal">{w.meaning}</TableCell><TableCell><SeverityTag severity={w.severity} /></TableCell><TableCell>{when(w.updatedAt)}</TableCell>
              <TableCell className="space-x-2 pr-4 text-right"><Button size="sm" variant="ghost" onClick={() => setPast(w)}>History</Button>{can && <><Button size="sm" variant="outline" onClick={() => setOpen(w)}>Change</Button><Button size="sm" variant="outline" disabled={act.busy} onClick={() => void act.run(async () => { await codeWords.update(w.codeWordId, { active: !w.active }); list.reload(); })}>{w.active ? "Switch off" : "Switch on"}</Button></>}</TableCell>
            </TableRow>))}</TableBody></Table>)}
      {list.data && !can && <p className="border-t px-4 py-2 text-sm text-muted-foreground">Only a supervisor can change this list.</p>}
    </Panel>
  );
}

const show = (v: unknown) => (Array.isArray(v) ? v.join(", ") || "none" : v === true ? "on" : v === false ? "off" : String(v));
function Past({ word, onClose }: { word: CodeWord; onClose: () => void }) {
  const { nameOf } = useLive();
  const got = useLoad(`code-word:${word.codeWordId}`, (signal) => codeWords.history(word.codeWordId, signal));
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}><DialogContent className="max-h-[90vh] overflow-y-auto bg-card">
      <DialogHeader><DialogTitle>History of “{word.phrase}”</DialogTitle><DialogDescription>Who changed it, and when. It cannot be edited.</DialogDescription></DialogHeader>
      {got.error ? <ErrorNote error={got.error} retry={got.reload} /> : !got.data ? <Loading rows={2} /> : (
        <ol className="space-y-3">{got.data.history.map((h, i) => (
          <li key={i}><p className="font-medium">{words(h.action)} by {nameOf(h.officerId)}</p><p className="text-sm text-muted-foreground">{when(h.at)}</p>
            {h.action !== "created" && <ul className="text-sm">{Object.entries(h.detail).map(([k, v]) => { const d = v as { from: unknown; to: unknown }; return <li key={k} className="break-words">{words(k)}: {show(d.from)} → {show(d.to)}</li>; })}</ul>}</li>))}</ol>)}
    </DialogContent></Dialog>
  );
}
