"use client";
import {
  AudioLines, Bell, BellOff, ChartColumn, ClipboardList, FileAudio, FolderOpen, LayoutDashboard, LogOut, Menu, Radio,
  ScrollText, Settings, Siren, Volume2, X, type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Empty } from "@/components/bits";
import { Why } from "@/components/finding-card";
import { Brand, Stripe } from "@/components/brand";
import { LanguageSelect } from "@/components/language-bar";
import { Button } from "@/components/ui/button";
import { categoryLabel, position, severityLabel, shortId, timeSpan, words } from "@/lib/format";
import { say, type Phrase } from "@/lib/i18n";
import { Said, useWords } from "@/lib/language";
import { LiveProvider, useLive } from "@/lib/live";
import type { Notice } from "@/lib/live-core";
import { mayOpen, reviews } from "@/lib/rules";
import { useSession } from "@/lib/session";
import { useAction } from "@/lib/use-load";
import { cn } from "@/lib/utils";

const NAV: [string, Phrase, LucideIcon][] = [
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

// Whether the menu is open on a wide screen: closed until the officer opens it, then as they left it in this browser.
const MENU_KEY = "vigilvoice.menu";
const menuWasOpen = () => { try { return localStorage.getItem(MENU_KEY) === "open"; } catch { return false; } };
const keepMenu = (open: boolean) => { try { localStorage.setItem(MENU_KEY, open ? "open" : "closed"); } catch { /* only for this page then */ } };

export function Shell({ children }: { children: React.ReactNode }) {
  const { t } = useWords();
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
          <h1 className="text-xl font-semibold">{t("The dashboard cannot reach the service")}</h1>
          <p className="mt-2 text-muted-foreground"><Said>{state.message}</Said> {t("No call is shown as monitored until the connection is back.")}</p>
          <div className="mt-4 flex flex-wrap items-center gap-3"><Button onClick={retry}>{t("Try again")}</Button><LanguageSelect /></div>
        </div>
      </main>
    );
  }
  if (login && !signedIn && state.phase !== "checking") return children;
  if (!signedIn || login) return <main className="grid min-h-dvh place-items-center"><p role="status" className="text-muted-foreground">{t("Checking sign-in…")}</p></main>;
  return <LiveProvider key={state.officer.staffNo}><Frame>{children}</Frame></LiveProvider>;
}

function Frame({ children }: { children: React.ReactNode }) {
  const { t } = useWords();
  const path = usePathname();
  const [open, setOpen] = useState(false); // over the page, on a small screen
  const [wide, setWide] = useState(menuWasOpen); // beside the page, on a wide one
  const { state } = useSession();
  const role = state.phase === "signed_in" ? state.officer.role : null;
  return (
    <div>
      <a href="#content" className="sr-only z-50 rounded bg-card p-3 focus:not-sr-only focus:fixed focus:top-2 focus:left-2">{t("Skip to content")}</a>
      {state.phase === "signed_in" && state.mode === "development" && (
        <p className="bg-gold px-4 py-1 text-center text-sm font-medium text-[#201703]">{t("Development sign-in: the staff number is not verified. Use acted or synthetic data only.")}</p>
      )}
      <TopBar onMenu={() => setOpen(true)} wide={wide} onWide={() => { keepMenu(!wide); setWide(!wide); }} />
      <div className={cn("transition-[grid-template-columns] duration-200 motion-reduce:transition-none lg:grid print:block!", wide ? "lg:grid-cols-[14.5rem_minmax(0,1fr)]" : "lg:grid-cols-[0rem_minmax(0,1fr)]")}>
      <aside id="menu" className={cn("z-40 bg-linear-to-b from-navy to-bar text-navy-text print:hidden!", open ? "fixed inset-y-0 left-0 w-64 overflow-y-auto shadow-xl" : "hidden", "lg:sticky lg:top-20 lg:block lg:h-[calc(100dvh-5rem)] lg:w-auto lg:overflow-x-hidden lg:overflow-y-auto lg:shadow-none lg:transition-[visibility] lg:duration-200", !wide && "lg:invisible")}>
        <div className="lg:w-58">
        <div className="flex items-center gap-2.5 border-b border-navy-line px-4 py-4 lg:hidden">
          <span className="text-lg font-semibold tracking-wide text-white">VIGILVOICE</span>
          <Button variant="ghost" size="icon-sm" className="ml-auto lg:hidden" onClick={() => setOpen(false)} aria-label={t("Close menu")}><X /></Button>
        </div>
        <nav aria-label={t("Main")} className="p-2">
          <ul className="space-y-0.5">
            {NAV.filter(([href]) => mayOpen(href, role)).map(([href, label, Icon]) => {
              const here = path === href;
              return (
                <li key={href}>
                  <Link href={href} onClick={() => setOpen(false)} aria-current={here ? "page" : undefined}
                    className={cn("flex items-center gap-3 rounded-md px-3 py-2 focus-visible:outline-white", here ? "bg-white font-semibold text-primary shadow-sm [&_svg]:text-saffron" : "hover:bg-white/12 hover:text-white")}>
                    <Icon className="size-[1.125rem]" aria-hidden />{t(label)}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>
        <p className="px-5 py-4 text-xs leading-relaxed">{t("AI findings are prompts for review. Only an officer decides.")}</p>
        </div>
      </aside>
      {open && <button aria-label={t("Close menu")} className="fixed inset-0 z-30 bg-black/50 lg:hidden" onClick={() => setOpen(false)} />}
      <div className="min-w-0">
        <div className="print:hidden"><Banners /></div>
        <main id="content" tabIndex={-1} className="mx-auto max-w-[96rem] px-4 py-5 outline-none sm:px-6">
          {mayOpen(path, role) ? children : <Empty title={t("Your role cannot open this page")}>{t("Each role sees only what it needs. Ask an administrator if this is wrong.")}</Empty>}
        </main>
      </div>
      </div>
    </div>
  );
}

function TopBar({ onMenu, wide, onWide }: { onMenu: () => void; wide: boolean; onWide: () => void }) {
  const { lang, t, l } = useWords();
  const { state, signOut } = useSession();
  const { connection, sound, setSound } = useLive();
  const leaving = useAction();
  const router = useRouter();
  if (state.phase !== "signed_in") return null;
  const { officer } = state;
  const links = {
    online: ["bg-good", t("Live updates on")], connecting: ["bg-gold", t("Connecting…")],
    reconnecting: ["bg-gold animate-pulse", t("Reconnecting…")], refused: ["bg-destructive", t("Live updates refused")], off: ["bg-muted-foreground", t("Totals only, no live updates")],
  } as const;
  const link = links[connection];
  return (
    <header className="z-20 bg-card shadow-sm lg:sticky lg:top-0 print:hidden">
    <div className="flex min-h-19 flex-wrap items-center gap-2 px-3 py-1.5 sm:gap-3 sm:px-6 lg:flex-nowrap">
      <Button variant="outline" size="icon" className="max-lg:hidden" onClick={onWide} aria-expanded={wide} aria-controls="menu" aria-label={t(wide ? "Close menu" : "Open menu")} title={t(wide ? "Close menu" : "Open menu")}>{wide ? <X /> : <Menu />}</Button>
      <div className="max-lg:w-full"><Brand /></div>
      <Button variant="ghost" size="icon" className="lg:hidden" onClick={onMenu} aria-label={t("Open menu")}><Menu /></Button>
      <p role="status" className="flex items-center gap-2 text-sm lg:ml-auto" title={connection === "refused" ? t("The backend refused the live connection. Check DASHBOARD_ORIGIN and this officer's role.") : undefined}>
        <span aria-hidden className={cn("size-2.5 rounded-full", link[0])} /><span className="max-sm:sr-only">{link[1]}</span>
      </p>
      <div className="flex items-center gap-1 max-lg:ml-auto sm:gap-2">
        <LanguageSelect />
        {reviews(officer.role) && <Button variant="ghost" size="sm" aria-pressed={sound} onClick={() => setSound(!sound)}>
          {sound ? <Volume2 /> : <BellOff />}<span className="max-sm:sr-only">{sound ? t("Alert sound on") : t("Alert sound off")}</span>
        </Button>}
        <div className="border-l pl-3 text-right text-sm leading-tight">
          <p className="font-medium">{officer.name ?? officer.staffNo}</p>
          <p className="text-xs text-muted-foreground">{officer.role ? l(words(officer.role)) : t("Role checked by the server")}</p>
        </div>
        <Button variant="ghost" size="icon" disabled={leaving.busy} aria-label={t("Sign out")} title={(leaving.error && say(lang, leaving.error.message)) ?? t("Sign out")}
          onClick={async () => { if (await leaving.run(signOut)) router.replace("/login"); }}><LogOut /></Button>
      </div>
    </div>
    <Stripe />
    </header>
  );
}

function useWhat() {
  const { t, l } = useWords();
  return (n: Notice) => t(n.startMs === null ? "{severity}: {category} in call {call}" : "{severity}: {category}, at {time} in call {call}", { severity: l(severityLabel(n.severity)), category: l(categoryLabel(n.category)), time: position(n.startMs), call: shortId(n.callId) });
}

/** The words that raised the alert and why. They arrive a moment after the banner. */
function NoticeWords({ notice: { preview: p, callId } }: { notice: Notice }) {
  const { lang, t, tn } = useWords();
  if (!p) return null;
  return (
    <span className="mt-1 block text-sm font-normal break-words">
      {p.words.slice(0, 2).map((w, i) => { const own = w.localized ?? (w.translation ? { text: w.translation, unsure: w.translationUnsure } : null); return <span key={i} className="block">{timeSpan(w, lang)} <q lang={w.language ?? undefined} className="font-semibold">{w.quote}</q>{own && <> (<span lang={w.localized ? lang : "en"}>{own.text}</span>{own.unsure && `, ${t("uncertain")}`})</>}</span>; })}
      {p.quotes > 2 && <span className="block">{tn(p.quotes - 2, "{n} more quote in the alert.", "{n} more quotes in the alert.")}</span>}
      <Why preview={p} callId={callId} className="line-clamp-2" />
    </span>
  );
}

function Banners() {
  const { notices, hideNotice, health, healthError, outdated, connection } = useLive();
  const { t, l } = useWords();
  const what = useWhat();
  const critical = notices.filter((n) => n.severity === "critical");
  const high = notices.filter((n) => n.severity === "high");
  return (
    <>
      {healthError
        ? <Strip>{t("System health cannot be read, so live capture is not confirmed.")} <Said>{healthError.message}</Said></Strip>
        : health && !health.captureAvailable && <Strip>{t("Live capture is not running. Calls are not being monitored or transcribed.")}</Strip>}
      {outdated && <Strip>{outdated}</Strip>}
      {health?.standIns && <p role="note" className="bg-navy px-4 py-2 text-sm font-medium text-white sm:px-6">{t("TEST STAND-INS: transcripts and alerts here come from local test programs, not from Google Gemini or Sarvam AI. They say nothing about real AI results.")}</p>}
      {connection === "refused" && <Strip>{t("Live alerts are not arriving. The backend refused the connection; open the alert list to check by hand.")}</Strip>}
      {health?.faults?.map((f) => <Strip key={f.service}>{t("{service} is not working.", { service: l(f.service) })} <Said>{f.detail}</Said></Strip>)}
      <div role="alert" className="sr-only">{critical[0] ? what(critical[0]) : ""}</div>
      <div role="status" className="sr-only">{high[0] ? what(high[0]) : ""}</div>
      {critical[0] && (
        <div className="flex flex-wrap items-center gap-3 bg-destructive px-4 py-3 text-white sm:px-6 [&_.text-gold-ink]:text-inherit">
          <Siren className="size-5 shrink-0" aria-hidden />
          <p className="min-w-0 flex-1 font-semibold">{what(critical[0])}
            <span className="block text-sm font-normal">{t(critical[0].source === "help_button" ? "Pressed on a live call. Check on the person now." : health?.standIns ? "From a test stand-in, not a real AI. An officer needs to look at the evidence." : "AI finding, not verified. An officer needs to look at the evidence.")}{critical.length > 1 && ` ${t("{n} more critical waiting.", { n: critical.length - 1 })}`}</span>
            <NoticeWords notice={critical[0]} /></p>
          <Button asChild variant="secondary"><Link href={`/alerts?id=${critical[0].alertId}`}>{t("Open alert")}</Link></Button>
        </div>
      )}
      {high.length > 0 && (
        <div className="flex flex-wrap items-center gap-3 border-b border-high/40 bg-high-soft px-4 py-2 text-high sm:px-6">
          <Bell className="size-4 shrink-0" aria-hidden />
          <p className="min-w-0 flex-1 text-sm font-medium">{high.length === 1 ? what(high[0]!) : t(high[0]!.startMs === null ? "{n} high-severity alerts are waiting. Newest: {category}" : "{n} high-severity alerts are waiting. Newest: {category} at {time}", { n: high.length, category: l(categoryLabel(high[0]!.category)), time: position(high[0]!.startMs) })}
            <NoticeWords notice={high[0]!} /></p>
          <Button asChild size="sm" variant="outline"><Link href={high.length === 1 ? `/alerts?id=${high[0]!.alertId}` : "/alerts"}>{t(high.length === 1 ? "Open alert" : "Open queue")}</Link></Button>
          <Button size="icon-sm" variant="ghost" aria-label={t("Hide this banner")} onClick={() => high.forEach((n) => hideNotice(n.alertId))}><X /></Button>
        </div>
      )}
    </>
  );
}
const Strip = ({ children }: { children: React.ReactNode }) =>
  <p role="status" className="border-b border-gold/60 bg-gold-soft px-4 py-2 text-sm font-medium text-gold-ink sm:px-6">{children}</p>;
