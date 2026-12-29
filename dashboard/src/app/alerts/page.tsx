"use client";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import { AlertView } from "@/components/alert-view";
import { Empty, ErrorNote, Loading, PageHeader, Select, SeverityTag, StatusTag } from "@/components/bits";
import { QuoteWords } from "@/components/finding-card";
import { LanguageToggle } from "@/components/language-bar";
import { Button } from "@/components/ui/button";
import { alerts } from "@/lib/api/endpoints";
import { ALERT_STATUSES, FINDING_CATEGORIES, SEVERITIES } from "@/lib/api/types";
import { ago, categoryLabel, categoryShort, position, severityLabel, shortId, statusLabel, timeSpan } from "@/lib/format";
import { useLive, useLiveEvent, useRefreshOnReconnect } from "@/lib/live";
import { ReportLanguage, useWords } from "@/lib/report-language";
import { usePages } from "@/lib/use-load";
import { cn } from "@/lib/utils";

const ACTIVE = ["open", "acknowledged", "under_review", "escalated"];

export default function Alerts() {
  return <ReportLanguage><Queue /></ReportLanguage>;
}
function Queue() {
  const { lang, t, l } = useWords();
  const params = useSearchParams();
  const router = useRouter();
  const id = params.get("id");
  const { nameOf } = useLive();
  const [status, setStatus] = useState(params.get("status") ?? "active");
  const [severity, setSeverity] = useState("");
  const [category, setCategory] = useState("");
  const [owner, setOwner] = useState(params.get("owner") ?? "");
  const [sort, setSort] = useState("urgent");
  const [held, setHeld] = useState(0);
  const inside = useRef(false);
  const list = useRef<HTMLDivElement>(null);

  const query = { status: status === "active" ? ACTIVE : status, severity, category, assignedTo: owner, sort, limit: 50, quotes: "true", ...(lang === "kn" ? { language: lang } : {}) };
  const queue = usePages(`alerts:${JSON.stringify(query)}`, async (cursor, signal) => {
    const page = await alerts.list({ ...query, cursor }, signal);
    return { items: page.alerts, nextCursor: page.nextCursor };
  });
  const refresh = () => { setHeld(0); queue.reload(); };
  useRefreshOnReconnect(refresh);
  useLiveEvent((e) => {
    if (!e.type.startsWith("alert.")) return;
    // Rows must not move under the pointer. Urgent alerts go in at once, and have a banner.
    if (e.type === "alert.created" && inside.current && (e.severity === "medium" || e.severity === "low")) setHeld((n) => n + 1);
    else queue.reload();
  });

  const open = (alertId: string) => router.push(`/alerts?id=${alertId}`, { scroll: false });
  const move = useEffectEvent((e: KeyboardEvent) => {
    const at = e.target as HTMLElement;
    if (e.metaKey || e.ctrlKey || e.altKey || at.closest("input, textarea, select, [role=dialog]")) return;
    if (e.key !== "j" && e.key !== "k") return;
    const rows = [...(list.current?.querySelectorAll<HTMLElement>("a[data-row]") ?? [])];
    if (!rows.length) return;
    const now = rows.indexOf(document.activeElement as HTMLElement);
    const next = now === -1 ? Math.max(0, rows.findIndex((r) => r.dataset.row === id)) : Math.min(rows.length - 1, Math.max(0, now + (e.key === "j" ? 1 : -1)));
    rows[next]?.focus();
  });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => move(e);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const all: [string, string] = ["", "All"];
  return (
    <>
      <title>AI alerts · VIGILVOICE</title>
      <div className={id ? "max-xl:hidden" : ""}>
        <PageHeader title="AI alerts" actions={!id && <LanguageToggle />}>Passages the system noticed and help requests. Each one is a prompt to look, not proof. Press J and K to move through the queue and Enter to open.</PageHeader>
      </div>
      <div className="grid items-start gap-4 xl:grid-cols-[27rem_minmax(0,1fr)]">
        <section aria-label="Alert queue" className={cn("rounded-lg border bg-card", id && "max-xl:hidden")}
          onPointerEnter={() => { inside.current = true; }} onPointerLeave={() => { inside.current = false; if (held) refresh(); }}
          onFocus={() => { inside.current = true; }} onBlur={() => { inside.current = false; }}>
          <div className="grid grid-cols-2 gap-2 border-b p-3">
            <Select label="Status" value={status} onChange={setStatus} options={[["active", "Needs attention"], ["", "All"], ...ALERT_STATUSES.map((s) => [s, statusLabel(s)] as const)]} />
            <Select label="Severity" value={severity} onChange={setSeverity} options={[all, ...SEVERITIES.map((s) => [s, severityLabel(s)] as const)]} />
            <Select label="Category" value={category} onChange={setCategory} options={[all, ...[...FINDING_CATEGORIES, "help_request"].map((c) => [c, categoryShort(c)] as const)]} />
            <Select label="Officer" value={owner} onChange={setOwner} options={[["", "Anyone"], ["me", "Me"], ["none", "Nobody yet"]]} />
            <Select className="col-span-2" label="Order" value={sort} onChange={setSort} options={[["urgent", "Most severe first"], ["newest", "Newest first"]]} />
          </div>
          {held > 0 && <Button variant="secondary" className="w-full rounded-none" onClick={refresh}>{held} new {held === 1 ? "alert" : "alerts"}. Show</Button>}
          {queue.error && <div className="p-3"><ErrorNote error={queue.error} retry={queue.reload} /></div>}
          {queue.loading ? <Loading rows={6} /> : queue.items && !queue.items.length ? (
            <Empty title="No alerts here">{status === "active" && !severity && !category && !owner ? "Nothing is waiting for an officer. New alerts appear here by themselves." : "No alert matches these filters."}</Empty>
          ) : (
            <div ref={list} className="divide-y xl:max-h-[calc(100dvh-20rem)] xl:overflow-y-auto">
              {queue.items?.map((a) => (
                <Link key={a.alertId} data-row={a.alertId} href={`/alerts?id=${a.alertId}`} scroll={false} aria-current={a.alertId === id || undefined}
                  className={cn("block px-3 py-2.5 outline-offset-[-2px] hover:bg-accent/60", a.alertId === id && "bg-accent shadow-[inset_4px_0_0_var(--gold)]")}>
                  <span className="flex items-center gap-2"><SeverityTag severity={a.severity} /><StatusTag status={a.status} /><span className="ml-auto text-xs text-muted-foreground">{ago(a.createdAt)}</span></span>
                  <span lang={lang} className="mt-1.5 block font-medium break-words">{l(categoryLabel(a.category))}</span>
                  {a.preview?.words.map((w, i) => <QuoteWords key={i} className="mt-1 text-sm" at={timeSpan(w, lang)} quote={w.quote} translation={w.translation} unsure={w.translationUnsure} language={w.language} kannada={w.kannada} />)}
                  {a.preview && <span lang={a.preview.explanationKannada ? "kn" : undefined} className="mt-1 line-clamp-2 text-sm text-muted-foreground">{t("Why:")} {a.preview.explanationKannada?.text ?? <>{lang === "kn" && <span lang="kn" className="font-medium text-gold-ink">[{t("Not translated yet")}] </span>}{a.preview.explanation}</>}</span>}
                  {a.preview?.notFoundAgain && <span className="mt-1 block text-sm text-gold-ink">{t("Not found again by the newest analysis")}</span>}
                  <span className="mt-1 block text-sm text-muted-foreground">{a.source === "help_button" ? "Help button, live call" : `Call ${shortId(a.callId)} at ${a.preview?.timing === "estimated" ? "about " : ""}${position(a.preview?.startMs ?? a.startMs)}`}{a.preview && a.preview.quotes > 1 && `, ${a.preview.quotes} quotes`}. {a.assignedTo ? nameOf(a.assignedTo) : "Nobody has it yet"}</span>
                </Link>
              ))}
              {queue.hasMore && <div className="p-3"><Button variant="outline" className="w-full" onClick={queue.more}>Load more</Button></div>}
            </div>
          )}
        </section>
        <div className={cn("min-w-0", !id && "max-xl:hidden")}>
          {id ? (
            <>
              <Button asChild variant="ghost" size="sm" className="mb-2 xl:hidden"><Link href="/alerts"><ArrowLeft />Back to the queue</Link></Button>
              <AlertView key={id} alertId={id} onChanged={queue.reload} />
            </>
          ) : <div className="rounded-lg border border-dashed border-input"><Empty title="Choose an alert" action={queue.items?.[0] && <Button onClick={() => open(queue.items![0]!.alertId)}>Open the first one</Button>}>Its evidence, the AI&apos;s reading and the actions you can take appear here.</Empty></div>}
        </div>
      </div>
    </>
  );
}
