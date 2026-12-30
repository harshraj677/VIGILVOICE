"use client";
import { useState } from "react";
import { Ask } from "@/components/ask";
import { Busy, Empty, ErrorNote, Facts, Loading, PageHeader, Panel, Unavailable } from "@/components/bits";
import { CodeWords } from "@/components/code-words";
import { ServiceHealth } from "@/components/health";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { alerts, auth, dashboard } from "@/lib/api/endpoints";
import type { Account, Role } from "@/lib/api/types";
import { providerLabel, when, words } from "@/lib/format";
import type { Phrase } from "@/lib/i18n";
import { Said, useWords } from "@/lib/language";
import { reviews } from "@/lib/rules";
import { useOfficer, useSession } from "@/lib/session";
import { useAction, useLoad } from "@/lib/use-load";

export default function Administration() {
  const { lang, t, l } = useWords();
  const me = useOfficer();
  const { state } = useSession();
  const dev = state.phase === "signed_in" && state.mode === "development";
  const admin = me.role === "admin";
  const session = useLoad("session", () => auth.me());
  const ends = session.data?.expiresAt;
  return (
    <>
      <title>{`${t("Administration")} · VIGILVOICE`}</title>
      <PageHeader title={t("Administration")}>{t("The state of the services, and who and what this prison has on record.")}</PageHeader>
      <div className="space-y-4">
        <ServiceHealth />
        {admin && <Accounts />}
        {admin && <People />}
        {(admin || me.role === "supervisor") && <Settings />}
        {reviews(me.role) && <CodeWords />}
        {!admin && <Reviewers />}
        <div className="grid items-start gap-4 lg:grid-cols-2">
          <Panel title={t("Your sign-in")}>
            <Facts items={[[t("Staff number"), me.staffNo], [t("Name"), me.name ?? t("Not known")], [t("Role"), me.role ? l(words(me.role)) : t("Not known")], [t("Prison"), me.prisonId ?? t("Not known")], [t("Method"), dev ? t("Development, no password") : t("Password")], [t("Sign-in ends"), ends ? t("{time}, or earlier if the screen is not used", { time: when(ends, lang) }) : dev ? t("It does not end by itself") : t("Not known")]]} />
            {dev && <p className="mt-4 text-sm text-muted-foreground">{t("Development sign-in trusts the staff number. It is for this computer and test data only.")}</p>}
          </Panel>
          {reviews(me.role) && <MissingAlerts />}
        </div>
      </div>
    </>
  );
}

const ROLES: Record<Role, Phrase> = { monitor: "Reviews calls and alerts", supervisor: "Also decides escalated alerts and exports reports", auditor: "Reads the audit log and totals", admin: "Manages accounts. Cannot open calls" };
function Accounts() {
  const me = useOfficer();
  const { t, tn, l } = useWords();
  const list = useLoad("accounts", (signal) => dashboard.accounts(signal));
  const [change, setChange] = useState<Account | null>(null);
  const [done, setDone] = useState<string | null>(null);
  return (
    <Panel title={t("Officer accounts")} note={t("Closing an account takes effect at the officer's next request. Nothing they did is removed.")} flush>
      {change && <Ask title={t(change.active ? "Close the account of {name}" : "Open the account of {name}", { name: change.name })} submit={change.active ? t("Close account") : t("Open account")} destructive={change.active} onClose={() => setChange(null)}
        description={t("Staff number {number}, {role}. The change and your reason are recorded in the audit log.", { number: change.staffNo, role: l(words(change.role)).toLowerCase() })} fields={[{ name: "reason", label: t("Reason"), kind: "area", max: 500 }]}
        onSubmit={async (v) => { const r = await dashboard.setActive(change.officerId, !change.active, v.reason!); setDone(`${t(r.active ? "The account of {name} is open." : "The account of {name} is closed.", { name: change.name })}${!r.active && r.openAlerts ? ` ${tn(r.openAlerts, "{n} alert assigned to them still waits; a supervisor should reassign.", "{n} alerts assigned to them still wait; a supervisor should reassign.")}` : ""}`); list.reload(); }} />}
      {done && <p role="status" className="border-b px-4 py-2 text-sm">{done}</p>}
      {list.error ? <div className="p-4"><ErrorNote error={list.error} retry={list.reload} /></div> : !list.data ? <Loading /> : (
        <Table className="max-md:text-xs [&_td]:whitespace-normal [&_th]:whitespace-normal"><TableHeader><TableRow><TableHead className="pl-4">{t("Name")}</TableHead><TableHead>{t("Staff number")}</TableHead><TableHead>{t("Role")}</TableHead><TableHead className="max-md:hidden">{t("What the role does")}</TableHead><TableHead>{t("Account")}</TableHead><TableHead className="pr-4"><span className="sr-only">{t("Change")}</span></TableHead></TableRow></TableHeader>
          <TableBody>{list.data.officers.map((o) => (
            <TableRow key={o.officerId}><TableCell className="pl-4 font-medium">{o.name}{o.officerId === me.id && ` (${t("you")})`}</TableCell><TableCell>{o.staffNo}</TableCell><TableCell>{l(words(o.role))}</TableCell><TableCell className="text-muted-foreground max-md:hidden">{t(ROLES[o.role])}</TableCell>
              <TableCell className={o.active ? "text-good" : "text-muted-foreground"}>{t(o.active ? "Open" : "Closed")}</TableCell>
              <TableCell className="pr-4 text-right">{list.data!.canChange && o.officerId !== me.id && <Button size="sm" variant="outline" aria-label={t(o.active ? "Close the account of {name}" : "Open the account of {name}", { name: o.name })} onClick={() => { setDone(null); setChange(o); }}>{t(o.active ? "Close" : "Open|account")}</Button>}</TableCell></TableRow>))}</TableBody></Table>)}
      <div className="border-t p-4"><Unavailable title={list.data && !list.data.canChange ? t("Accounts can only be read here") : t("New accounts, roles and passwords")}>{list.data && !list.data.canChange ? `${t("Closing an account needs a database change that is not applied yet.")} ` : ""}{t("An operator adds officers and sets roles and passwords on the server.")}</Unavailable></div>
    </Panel>
  );
}

function People() {
  const { t, l } = useWords();
  const [q, setQ] = useState("");
  const list = useLoad(`people:${q}`, (signal) => dashboard.people(q, signal));
  return (
    <Panel title={t("Prisoners and approved contacts")} note={t("Read only. Showing these names is recorded in the audit log.")} flush>
      <div className="border-b p-4"><Input type="search" aria-label={t("Search by prisoner number or name")} placeholder={t("Prisoner number or name")} className="max-w-xs bg-card" maxLength={100} value={q} onChange={(e) => setQ(e.target.value)} /></div>
      {list.error ? <div className="p-4"><ErrorNote error={list.error} retry={list.reload} /></div> : !list.data ? <Loading /> : !list.data.people.length ? <Empty title={q ? t("No prisoner matches") : t("No prisoners are on record")}>{q ? undefined : t("An operator adds these records on the server.")}</Empty> : (
        <Table className="max-md:text-xs [&_td]:whitespace-normal [&_th]:whitespace-normal"><TableHeader><TableRow><TableHead className="pl-4">{t("Prisoner")}</TableHead><TableHead className="pr-4">{t("Approved contacts")}</TableHead></TableRow></TableHeader>
          <TableBody>{list.data.people.map((p) => <TableRow key={p.inmateId}><TableCell className="pl-4 align-top"><span className="font-medium">{p.prisonerNo}</span> {p.name}</TableCell>
            <TableCell className="pr-4">{p.contacts.length ? <ul>{p.contacts.map((c) => <li key={c.contactId}>{t("{relation}, number ending {end}", { relation: l(words(c.relation)), end: c.phoneEnding })}{c.privileged && <b className="font-medium">, {t("privileged: never monitored")}</b>}{!c.verified && <span className="text-high">, {t("not verified")}</span>}</li>)}</ul> : t("None")}</TableCell></TableRow>)}</TableBody></Table>)}
      {list.data?.more && <p className="border-t px-4 py-2 text-sm text-muted-foreground">{t("Only the first 50 are shown. Search to find others.")}</p>}
    </Panel>
  );
}

const yes = (v: unknown): string => // for `l`
  (v === null || v === undefined ? "Not part of this version" : v === true ? "On" : v === false ? "Off" : String(v));
const STATE = { on: ["On", "text-good"], off: ["Off", "text-high"], warning: ["Check", "text-high"], unknown: ["Not known", "text-muted-foreground"] } as const;
function Settings() {
  const { lang, t, l } = useWords();
  const got = useLoad("settings", (signal) => dashboard.settings(signal));
  const s = got.data?.settings;
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Panel title={t("How the system is set up")} note={t("Read only. An operator changes these on the server.")}>
        {got.error ? <ErrorNote error={got.error} retry={got.reload} /> : !s ? <Loading rows={3} /> : <Facts items={[[t("Environment"), l(words(String(s.environment)))], [t("Password sign-in"), l(yes(s.passwordSignIn))], [t("Development sign-in"), l(yes(s.developmentSignIn))], [t("Signed out when idle for"), s.sessionIdleMinutes === null ? t("Not part of this version") : t("{n} min", { n: Number(s.sessionIdleMinutes) })],
          [t("Transcription of recordings"), l(yes(s.recordedTranscription))], [t("Recording speech model"), s.recordedModel ? String(s.recordedModel) : t("Not known")], [t("Live transcription"), l(yes(s.liveTranscription))], [t("Live speech model"), String(s.liveModel)], [t("AI detection"), l(yes(s.detection))], [t("Detection model"), String(s.detectionModel)], [t("Fallback AI provider"), s.fallbackProvider ? providerLabel(String(s.fallbackProvider).toLowerCase()) : l("None")], [t("Largest upload"), `${s.maxUploadMb} MB`], [t("Longest call"), t("{n} min", { n: Number(s.maxCallMinutes) })]]} />}
      </Panel>
      {got.data?.security && <Panel title={t("Security controls")} note={t("What this service can see of itself. It is not a security approval.")} flush>
        <Table className="max-md:text-xs [&_td]:whitespace-normal [&_th]:whitespace-normal"><TableHeader><TableRow><TableHead className="pl-4">{t("Control")}</TableHead><TableHead>{t("State")}</TableHead><TableHead className="pr-4">{t("What it means")}</TableHead></TableRow></TableHeader>
          <TableBody>{got.data.security.map((c) => <TableRow key={c.name}><TableCell className="pl-4 align-top font-medium whitespace-normal">{l(c.name)}</TableCell><TableCell className={`align-top ${STATE[c.state][1]}`}>{t(STATE[c.state][0])}</TableCell><TableCell className="pr-4 whitespace-normal text-muted-foreground"><Said>{c.detail}</Said></TableCell></TableRow>)}</TableBody></Table>
      </Panel>}
      <Panel title={t("Monitoring authorities in use")} note={t("The order or approval number given for each call. It cannot be changed here.")} flush>
        {got.error ? <div className="p-4"><ErrorNote error={got.error} retry={got.reload} /></div> : !got.data ? <Loading rows={3} /> : got.data.authorities.length ? (
          <Table className="max-md:text-xs [&_td]:whitespace-normal [&_th]:whitespace-normal"><TableHeader><TableRow><TableHead className="pl-4">{t("Reference")}</TableHead><TableHead className="text-right">{t("Calls")}</TableHead><TableHead className="pr-4">{t("Latest call")}</TableHead></TableRow></TableHeader>
            <TableBody>{got.data.authorities.map((a) => <TableRow key={a.reference}><TableCell className="pl-4 font-medium break-words whitespace-normal">{a.reference}</TableCell><TableCell className="text-right tabular-nums">{a.calls}</TableCell><TableCell className="pr-4">{when(a.lastUsed, lang)}</TableCell></TableRow>)}</TableBody></Table>
        ) : <Empty title={t("No call has an authority yet")} />}
      </Panel>
    </div>
  );
}

function Reviewers() {
  const { t, l } = useWords();
  const me = useOfficer();
  const people = useLoad("officers", (signal) => alerts.assignees(signal));
  return (
    <Panel title={t("Officers who can review alerts")} flush>
      {people.error ? <div className="p-4"><ErrorNote error={people.error} retry={people.reload} /></div> : !people.data ? <Loading /> : (
        <Table className="max-md:text-xs [&_td]:whitespace-normal [&_th]:whitespace-normal"><TableHeader><TableRow><TableHead className="pl-4">{t("Name")}</TableHead><TableHead className="pr-4">{t("Role")}</TableHead></TableRow></TableHeader>
          <TableBody>{people.data.officers.map((o) => <TableRow key={o.officerId}><TableCell className="pl-4 font-medium">{o.name}{o.officerId === me.id && ` (${t("you")})`}</TableCell><TableCell className="pr-4">{l(words(o.role))}</TableCell></TableRow>)}</TableBody></Table>)}
    </Panel>
  );
}

function MissingAlerts() {
  const { t, tn } = useWords();
  const { busy, error, run } = useAction();
  const [done, setDone] = useState<string | null>(null);
  return (
    <Panel title={t("Findings without an alert")}>
      <p className="text-sm text-muted-foreground">{t("New findings raise their alerts by themselves. Use this for older findings, made before alerts existed. It is safe to repeat.")}</p>
      <Button className="mt-3" variant="outline" disabled={busy} onClick={() => { setDone(null); void run(async () => { const r = await alerts.processDetections(); setDone(r.created.length ? tn(r.created.length, "{n} alert raised.", "{n} alerts raised.") : t("Every finding already has its alert.")); }); }}>{busy && <Busy />}{t("Check for missing alerts")}</Button>
      {done && <p role="status" className="mt-2 text-sm">{done}</p>}{error && <ErrorNote className="mt-3" error={error} />}
    </Panel>
  );
}
