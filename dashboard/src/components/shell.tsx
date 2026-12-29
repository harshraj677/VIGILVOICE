"use client";
import {
  AudioLines, Bell, BellOff, ChartColumn, ClipboardList, FileAudio, FolderOpen, LayoutDashboard, LogOut, Menu, Radio,
  ScrollText, Settings, Siren, Volume2, X, type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Empty } from "@/components/bits";
import { Emblem } from "@/components/emblem";
import { Button } from "@/components/ui/button";
import { categoryLabel, plural, position, severityLabel, timeSpan, words } from "@/lib/format";
import { LiveProvider, useLive } from "@/lib/live";
import type { Notice } from "@/lib/live-core";
import { mayOpen, reviews } from "@/lib/rules";
import { useSession } from "@/lib/session";
import { useAction } from "@/lib/use-load";
import { cn } from "@/lib/utils";

const NAV: [string, string, LucideIcon][] = [
  ["/", "Command centre", LayoutDashboard],
  ["/live", "Live monitoring", Radio],
  ["/recordings", "Recorded audio", FileAudio],
  ["/alerts", "AI alerts", Siren],
  ["/incidents", "Incidents", FolderOpen],
  ["/transcripts", "Transcripts", ScrollText],
  ["/player", "Audio player", AudioLines],
  ["/reports", "Reports", ChartColumn],
  ["/audit", "Audit log", ClipboardList],
  ["/admin", "Administration", Settings],
];

export function Shell({ children }: { children: React.ReactNode }) {
  const { state, retry } = useSession();
  const path = usePathname();
  const router = useRouter();
  const login = path === "/login";
  const signedIn = state.phase === "signed_in";
  useEffect(() => {
    if (state.phase === "signed_out" && !login) router.replace("/login");
    if (signedIn && login) router.replace("/");
  }, [state.phase, signedIn, login, router]);

  if (state.phase === "unreachable") {
    return (
      <main className="grid min-h-dvh place-items-center p-6">
        <div role="alert" className="max-w-md rounded-lg border bg-card p-6">
          <h1 className="text-xl font-semibold">The dashboard cannot reach the service</h1>
          <p className="mt-2 text-muted-foreground">{state.message} No call is shown as monitored until the connection is back.</p>
          <Button className="mt-4" onClick={retry}>Try again</Button>
        </div>
      </main>
    );
  }
  if (login && !signedIn && state.phase !== "checking") return children;
  if (!signedIn || login) return <main className="grid min-h-dvh place-items-center"><p role="status" className="text-muted-foreground">Checking sign-in…</p></main>;
  return <LiveProvider key={state.officer.staffNo}><Frame>{children}</Frame></LiveProvider>;
}

function Frame({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const { state } = useSession();
  const role = state.phase === "signed_in" ? state.officer.role : null;
  return (
    <div className="lg:grid lg:min-h-dvh lg:grid-cols-[14.5rem_minmax(0,1fr)] print:block!">
      <a href="#content" className="sr-only z-50 rounded bg-card p-3 focus:not-sr-only focus:fixed focus:top-2 focus:left-2">Skip to content</a>
      <aside className={cn("z-40 bg-navy text-navy-text print:hidden!", open ? "fixed inset-y-0 left-0 w-64 overflow-y-auto shadow-xl" : "hidden", "lg:sticky lg:top-0 lg:block lg:h-dvh lg:w-auto lg:overflow-y-auto lg:shadow-none")}>
        <div className="flex items-center gap-2.5 border-b border-navy-line px-4 py-4">
          <Emblem className="h-9" />
          <span className="text-lg font-semibold tracking-wide text-white">VIGILVOICE</span>
          <Button variant="ghost" size="icon-sm" className="ml-auto lg:hidden" onClick={() => setOpen(false)} aria-label="Close menu"><X /></Button>
        </div>
        <nav aria-label="Main" className="p-2">
          <ul className="space-y-0.5">
            {NAV.filter(([href]) => mayOpen(href, role)).map(([href, label, Icon]) => {
              const here = path === href;
              return (
                <li key={href}>
                  <Link href={href} onClick={() => setOpen(false)} aria-current={here ? "page" : undefined}
                    className={cn("flex items-center gap-3 rounded-md px-3 py-2 focus-visible:outline-white", here ? "bg-white/12 font-semibold text-white [&_svg]:text-gold" : "hover:bg-white/6 hover:text-white")}>
                    <Icon className="size-[1.125rem]" aria-hidden />{label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>
        <p className="px-5 py-4 text-xs leading-relaxed">AI findings are prompts for review. Only an officer decides.</p>
      </aside>
      {open && <button aria-label="Close menu" className="fixed inset-0 z-30 bg-black/50 lg:hidden" onClick={() => setOpen(false)} />}
      <div className="min-w-0">
        {state.phase === "signed_in" && state.mode === "development" && (
          <p className="bg-gold px-4 py-1 text-center text-sm font-medium text-[#201703]">Development sign-in: the staff number is not verified. Use acted or synthetic data only.</p>
        )}
        <TopBar onMenu={() => setOpen(true)} />
        <div className="print:hidden"><Banners /></div>
        <main id="content" tabIndex={-1} className="mx-auto max-w-[96rem] px-4 py-5 outline-none sm:px-6">
          {mayOpen(path, role) ? children : <Empty title="Your role cannot open this page">Each role sees only what it needs. Ask an administrator if this is wrong.</Empty>}
        </main>
      </div>
    </div>
  );
}

function TopBar({ onMenu }: { onMenu: () => void }) {
  const { state, signOut } = useSession();
  const { connection, sound, setSound } = useLive();
  const leaving = useAction();
  const router = useRouter();
  if (state.phase !== "signed_in") return null;
  const { officer } = state;
  const link = {
    online: ["bg-good", "Live updates on"], connecting: ["bg-gold", "Connecting…"],
    reconnecting: ["bg-gold animate-pulse", "Reconnecting…"], refused: ["bg-destructive", "Live updates refused"], off: ["bg-muted-foreground", "Totals only, no live updates"],
  }[connection];
  return (
    <div className="sticky top-0 z-20 flex print:hidden min-h-14 items-center gap-2 border-b bg-card px-3 sm:gap-3 sm:px-6">
      <Button variant="ghost" size="icon" className="lg:hidden" onClick={onMenu} aria-label="Open menu"><Menu /></Button>
      <p role="status" className="flex items-center gap-2 text-sm" title={connection === "refused" ? "The backend refused the live connection. Check DASHBOARD_ORIGIN and this officer's role." : undefined}>
        <span aria-hidden className={cn("size-2.5 rounded-full", link[0])} /><span className="max-sm:sr-only">{link[1]}</span>
      </p>
      <div className="ml-auto flex items-center gap-1 sm:gap-2">
        {reviews(officer.role) && <Button variant="ghost" size="sm" aria-pressed={sound} onClick={() => setSound(!sound)}>
          {sound ? <Volume2 /> : <BellOff />}<span className="max-sm:sr-only">{sound ? "Alert sound on" : "Alert sound off"}</span>
        </Button>}
        <div className="border-l pl-3 text-right text-sm leading-tight">
          <p className="font-medium">{officer.name ?? officer.staffNo}</p>
          <p className="text-xs text-muted-foreground">{officer.role ? words(officer.role) : "Role checked by the server"}</p>
        </div>
        <Button variant="ghost" size="icon" disabled={leaving.busy} aria-label="Sign out" title={leaving.error?.message ?? "Sign out"}
          onClick={async () => { if (await leaving.run(signOut)) router.replace("/login"); }}><LogOut /></Button>
      </div>
    </div>
  );
}

const what = (n: Notice) => `${severityLabel(n.severity)}: ${categoryLabel(n.category)}${n.startMs === null ? "" : ` at ${position(n.startMs)} in the call`}`;

/** The words that raised the alert and why. They arrive a moment after the banner. */
function NoticeWords({ notice: { preview: p } }: { notice: Notice }) {
  if (!p) return null;
  return (
    <span className="mt-1 block text-sm font-normal break-words">
      {p.words.slice(0, 2).map((w, i) => <span key={i} className="block">{timeSpan(w)} <q lang={w.language ?? undefined} className="font-semibold">{w.quote}</q>{w.translation && ` (${w.translation}${w.translationUnsure ? ", uncertain" : ""})`}</span>)}
      {p.quotes > 2 && <span className="block">{plural(p.quotes - 2, "more quote")} in the alert.</span>}
      <span className="line-clamp-2">Why: {p.explanation}</span>
    </span>
  );
}

function Banners() {
  const { notices, hideNotice, health, healthError, connection } = useLive();
  const critical = notices.filter((n) => n.severity === "critical");
  const high = notices.filter((n) => n.severity === "high");
  return (
    <>
      {healthError
        ? <Strip>System health cannot be read, so live capture is not confirmed. {healthError.message}</Strip>
        : health && !health.captureAvailable && <Strip>Live capture is not running. Calls are not being monitored or transcribed.</Strip>}
      {connection === "refused" && <Strip>Live alerts are not arriving. The backend refused the connection; open the alert list to check by hand.</Strip>}
      {health?.faults?.map((f) => <Strip key={f.service}>{f.service} is not working. {f.detail}</Strip>)}
      <div role="alert" className="sr-only">{critical[0] ? what(critical[0]) : ""}</div>
      <div role="status" className="sr-only">{high[0] ? what(high[0]) : ""}</div>
      {critical[0] && (
        <div className="flex flex-wrap items-center gap-3 bg-destructive px-4 py-3 text-white sm:px-6">
          <Siren className="size-5 shrink-0" aria-hidden />
          <p className="min-w-0 flex-1 font-semibold">{what(critical[0])}
            <span className="block text-sm font-normal">{critical[0].source === "help_button" ? "Pressed on a live call. Check on the person now." : "AI finding, not verified. An officer needs to look at the evidence."}{critical.length > 1 && ` ${critical.length - 1} more critical waiting.`}</span>
            <NoticeWords notice={critical[0]} /></p>
          <Button asChild variant="secondary"><Link href={`/alerts?id=${critical[0].alertId}`}>Open alert</Link></Button>
        </div>
      )}
      {high.length > 0 && (
        <div className="flex flex-wrap items-center gap-3 border-b border-high/40 bg-high-soft px-4 py-2 text-high sm:px-6">
          <Bell className="size-4 shrink-0" aria-hidden />
          <p className="min-w-0 flex-1 text-sm font-medium">{high.length === 1 ? what(high[0]!) : `${high.length} high-severity alerts are waiting. Newest: ${categoryLabel(high[0]!.category)}${high[0]!.startMs === null ? "" : ` at ${position(high[0]!.startMs)}`}`}
            <NoticeWords notice={high[0]!} /></p>
          <Button asChild size="sm" variant="outline"><Link href={high.length === 1 ? `/alerts?id=${high[0]!.alertId}` : "/alerts"}>{high.length === 1 ? "Open alert" : "Open queue"}</Link></Button>
          <Button size="icon-sm" variant="ghost" aria-label="Hide this banner" onClick={() => high.forEach((n) => hideNotice(n.alertId))}><X /></Button>
        </div>
      )}
    </>
  );
}
const Strip = ({ children }: { children: React.ReactNode }) =>
  <p role="status" className="border-b border-gold/60 bg-gold-soft px-4 py-2 text-sm font-medium text-gold-ink sm:px-6">{children}</p>;
