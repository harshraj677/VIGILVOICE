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
import type { Account } from "@/lib/api/types";
import { plural, when, words } from "@/lib/format";
import { reviews } from "@/lib/rules";
import { useOfficer, useSession } from "@/lib/session";
import { useAction, useLoad } from "@/lib/use-load";

export default function Administration() {
  const me = useOfficer();
  const { state } = useSession();
  const dev = state.phase === "signed_in" && state.mode === "development";
  const admin = me.role === "admin";
  const session = useLoad("session", () => auth.me());
  const ends = session.data?.expiresAt;
  return (
    <>
      <title>Administration · VIGILVOICE</title>
      <PageHeader title="Administration">The state of the services, and who and what this prison has on record.</PageHeader>
      <div className="space-y-4">
        <ServiceHealth />
        {admin && <Accounts />}
        {admin && <People />}
        {(admin || me.role === "supervisor") && <Settings />}
        {reviews(me.role) && <CodeWords />}
        {!admin && <Reviewers />}
        <div className="grid items-start gap-4 lg:grid-cols-2">
          <Panel title="Your sign-in">
            <Facts items={[["Staff number", me.staffNo], ["Name", me.name ?? "Not known"], ["Role", me.role ? words(me.role) : "Not known"], ["Prison", me.prisonId ?? "Not known"], ["Method", dev ? "Development, no password" : "Password"], ["Sign-in ends", ends ? `${when(ends)}, or earlier if the screen is not used` : dev ? "It does not end by itself" : "Not known"]]} />
            {dev && <p className="mt-4 text-sm text-muted-foreground">Development sign-in trusts the staff number. It is for this computer and test data only.</p>}
          </Panel>
          {reviews(me.role) && <MissingAlerts />}
        </div>
      </div>
    </>
  );
}

const ROLES = { monitor: "Reviews calls and alerts", supervisor: "Also decides escalated alerts and exports reports", auditor: "Reads the audit log and totals", admin: "Manages accounts. Cannot open calls" };
function Accounts() {
  const me = useOfficer();
  const list = useLoad("accounts", (signal) => dashboard.accounts(signal));
  const [change, setChange] = useState<Account | null>(null);
  const [done, setDone] = useState<string | null>(null);
  return (
    <Panel title="Officer accounts" note="Closing an account takes effect at the officer's next request. Nothing they did is removed." flush>
      {change && <Ask title={`${change.active ? "Close" : "Open"} the account of ${change.name}`} submit={change.active ? "Close account" : "Open account"} destructive={change.active} onClose={() => setChange(null)}
        description={`Staff number ${change.staffNo}, ${change.role}. The change and your reason are recorded in the audit log.`} fields={[{ name: "reason", label: "Reason", kind: "area", max: 500 }]}
        onSubmit={async (v) => { const r = await dashboard.setActive(change.officerId, !change.active, v.reason!); setDone(`The account of ${change.name} is ${r.active ? "open" : "closed"}.${!r.active && r.openAlerts ? ` ${plural(r.openAlerts, "alert")} assigned to them still ${r.openAlerts === 1 ? "waits" : "wait"}; a supervisor should reassign.` : ""}`); list.reload(); }} />}
      {done && <p role="status" className="border-b px-4 py-2 text-sm">{done}</p>}
      {list.error ? <div className="p-4"><ErrorNote error={list.error} retry={list.reload} /></div> : !list.data ? <Loading /> : (
        <Table><TableHeader><TableRow><TableHead className="pl-4">Name</TableHead><TableHead>Staff number</TableHead><TableHead>Role</TableHead><TableHead>What the role does</TableHead><TableHead>Account</TableHead><TableHead className="pr-4"><span className="sr-only">Change</span></TableHead></TableRow></TableHeader>
          <TableBody>{list.data.officers.map((o) => (
            <TableRow key={o.officerId}><TableCell className="pl-4 font-medium">{o.name}{o.officerId === me.id && " (you)"}</TableCell><TableCell>{o.staffNo}</TableCell><TableCell>{words(o.role)}</TableCell><TableCell className="text-muted-foreground">{ROLES[o.role]}</TableCell>
              <TableCell className={o.active ? "text-good" : "text-muted-foreground"}>{o.active ? "Open" : "Closed"}</TableCell>
              <TableCell className="pr-4 text-right">{list.data!.canChange && o.officerId !== me.id && <Button size="sm" variant="outline" aria-label={`${o.active ? "Close" : "Open"} the account of ${o.name}`} onClick={() => { setDone(null); setChange(o); }}>{o.active ? "Close" : "Open"}</Button>}</TableCell></TableRow>))}</TableBody></Table>)}
      <div className="border-t p-4"><Unavailable title={list.data && !list.data.canChange ? "Accounts can only be read here" : "New accounts, roles and passwords"}>{list.data && !list.data.canChange ? "Closing an account needs a database change that is not applied yet. " : ""}An operator adds officers and sets roles and passwords on the server.</Unavailable></div>
    </Panel>
  );
}

function People() {
  const [q, setQ] = useState("");
  const list = useLoad(`people:${q}`, (signal) => dashboard.people(q, signal));
  return (
    <Panel title="Prisoners and approved contacts" note="Read only. Showing these names is recorded in the audit log." flush>
      <div className="border-b p-4"><Input type="search" aria-label="Search by prisoner number or name" placeholder="Prisoner number or name" className="max-w-xs bg-card" maxLength={100} value={q} onChange={(e) => setQ(e.target.value)} /></div>
      {list.error ? <div className="p-4"><ErrorNote error={list.error} retry={list.reload} /></div> : !list.data ? <Loading /> : !list.data.people.length ? <Empty title={q ? "No prisoner matches" : "No prisoners are on record"}>{q ? undefined : "An operator adds these records on the server."}</Empty> : (
        <Table><TableHeader><TableRow><TableHead className="pl-4">Prisoner</TableHead><TableHead className="pr-4">Approved contacts</TableHead></TableRow></TableHeader>
          <TableBody>{list.data.people.map((p) => <TableRow key={p.inmateId}><TableCell className="pl-4 align-top"><span className="font-medium">{p.prisonerNo}</span> {p.name}</TableCell>
            <TableCell className="pr-4">{p.contacts.length ? <ul>{p.contacts.map((c) => <li key={c.contactId}>{words(c.relation)}, number ending {c.phoneEnding}{c.privileged && <b className="font-medium">, privileged: never monitored</b>}{!c.verified && <span className="text-high">, not verified</span>}</li>)}</ul> : "None"}</TableCell></TableRow>)}</TableBody></Table>)}
      {list.data?.more && <p className="border-t px-4 py-2 text-sm text-muted-foreground">Only the first 50 are shown. Search to find others.</p>}
    </Panel>
  );
}

const yes = (v: unknown) => (v === null || v === undefined ? "Not part of this version" : v === true ? "On" : v === false ? "Off" : String(v));
const STATE = { on: ["On", "text-good"], off: ["Off", "text-high"], warning: ["Check", "text-high"], unknown: ["Not known", "text-muted-foreground"] } as const;
function Settings() {
  const got = useLoad("settings", (signal) => dashboard.settings(signal));
  const s = got.data?.settings;
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Panel title="How the system is set up" note="Read only. An operator changes these on the server.">
        {got.error ? <ErrorNote error={got.error} retry={got.reload} /> : !s ? <Loading rows={3} /> : <Facts items={[["Environment", words(String(s.environment))], ["Password sign-in", yes(s.passwordSignIn)], ["Development sign-in", yes(s.developmentSignIn)], ["Signed out when idle for", s.sessionIdleMinutes === null ? "Not part of this version" : `${s.sessionIdleMinutes} min`],
          ["Transcription of recordings", yes(s.recordedTranscription)], ["Recording speech model", String(s.recordedModel ?? "Not known")], ["Live transcription", yes(s.liveTranscription)], ["Live speech model", String(s.liveModel)], ["AI detection", yes(s.detection)], ["Detection model", String(s.detectionModel)], ["Fallback AI provider", s.fallbackProvider ? words(String(s.fallbackProvider).toLowerCase()) : "None"], ["Largest upload", `${s.maxUploadMb} MB`], ["Longest call", `${s.maxCallMinutes} min`]]} />}
      </Panel>
      {got.data?.security && <Panel title="Security controls" note="What this service can see of itself. It is not a security approval." flush>
        <Table><TableHeader><TableRow><TableHead className="pl-4">Control</TableHead><TableHead>State</TableHead><TableHead className="pr-4">What it means</TableHead></TableRow></TableHeader>
          <TableBody>{got.data.security.map((c) => <TableRow key={c.name}><TableCell className="pl-4 align-top font-medium whitespace-normal">{c.name}</TableCell><TableCell className={`align-top ${STATE[c.state][1]}`}>{STATE[c.state][0]}</TableCell><TableCell className="pr-4 whitespace-normal text-muted-foreground">{c.detail}</TableCell></TableRow>)}</TableBody></Table>
      </Panel>}
      <Panel title="Monitoring authorities in use" note="The order or approval number given for each call. It cannot be changed here." flush>
        {got.error ? <div className="p-4"><ErrorNote error={got.error} retry={got.reload} /></div> : !got.data ? <Loading rows={3} /> : got.data.authorities.length ? (
          <Table><TableHeader><TableRow><TableHead className="pl-4">Reference</TableHead><TableHead className="text-right">Calls</TableHead><TableHead className="pr-4">Latest call</TableHead></TableRow></TableHeader>
            <TableBody>{got.data.authorities.map((a) => <TableRow key={a.reference}><TableCell className="pl-4 font-medium break-words whitespace-normal">{a.reference}</TableCell><TableCell className="text-right tabular-nums">{a.calls}</TableCell><TableCell className="pr-4">{when(a.lastUsed)}</TableCell></TableRow>)}</TableBody></Table>
        ) : <Empty title="No call has an authority yet" />}
      </Panel>
    </div>
  );
}

function Reviewers() {
  const me = useOfficer();
  const people = useLoad("officers", (signal) => alerts.assignees(signal));
  return (
    <Panel title="Officers who can review alerts" flush>
      {people.error ? <div className="p-4"><ErrorNote error={people.error} retry={people.reload} /></div> : !people.data ? <Loading /> : (
        <Table><TableHeader><TableRow><TableHead className="pl-4">Name</TableHead><TableHead className="pr-4">Role</TableHead></TableRow></TableHeader>
          <TableBody>{people.data.officers.map((o) => <TableRow key={o.officerId}><TableCell className="pl-4 font-medium">{o.name}{o.officerId === me.id && " (you)"}</TableCell><TableCell className="pr-4">{words(o.role)}</TableCell></TableRow>)}</TableBody></Table>)}
    </Panel>
  );
}

function MissingAlerts() {
  const { busy, error, run } = useAction();
  const [done, setDone] = useState<string | null>(null);
  return (
    <Panel title="Findings without an alert">
      <p className="text-sm text-muted-foreground">New findings raise their alerts by themselves. Use this for older findings, made before alerts existed. It is safe to repeat.</p>
      <Button className="mt-3" variant="outline" disabled={busy} onClick={() => { setDone(null); void run(async () => { const r = await alerts.processDetections(); setDone(r.created.length ? `${plural(r.created.length, "alert")} raised.` : "Every finding already has its alert."); }); }}>{busy && <Busy />}Check for missing alerts</Button>
      {done && <p role="status" className="mt-2 text-sm">{done}</p>}{error && <ErrorNote className="mt-3" error={error} />}
    </Panel>
  );
}
