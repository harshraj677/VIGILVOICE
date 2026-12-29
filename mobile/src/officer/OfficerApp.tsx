import { useCallback, useEffect, useRef, useState } from "react";
import { AppState, Pressable, StyleSheet, View } from "react-native";
import { ApiError } from "@/api/http";
import { apiUrl } from "@/config";
import { color } from "@/theme";
import { Ask, Button, Card, Field, Loading, Notice, Row, Screen, T, type Tone, useEvery } from "@/ui";
import { type Alert, type AlertDetail, type AlertStatus, type Incident, type Mode, type Officer, OfficerApi, SEVERITIES, type Severity } from "./api";
import { type Event_, Feed, type FeedState, waitingAfter } from "./feed";

const IDLE_MS = 15 * 60_000;
const MAY = ["monitor", "supervisor"]; // the backend refuses the others too
const CATEGORY: Record<string, string> = {
  threat: "Threat", abuse: "Abuse", coercion: "Coercion", planned_violence: "Planned violence", escape: "Escape",
  prohibited_activity: "Prohibited activity", distress: "Distress", help_request: "Help request", other: "Other",
};
const words = (s: string) => { const t = s.replaceAll("_", " "); return t.charAt(0).toUpperCase() + t.slice(1); };
const category = (c: string) => CATEGORY[c] ?? words(c);
const when = (iso: string) => new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const said = (e: unknown) => (e instanceof ApiError ? e.message : "The request failed. Try again.");
const TONE: Record<Severity, string> = { critical: color.red, high: color.high, medium: color.goldInk, low: color.soft };
const WAITING: AlertStatus[] = ["open", "acknowledged", "under_review", "escalated"];

type State = { at: "checking" } | { at: "unreachable" } | { at: "out"; mode: Mode; message?: string } | { at: "in"; mode: Mode; officer: Officer };

export function OfficerApp({ api: given }: { api?: OfficerApi }) {
  const [api] = useState(() => given ?? new OfficerApi(apiUrl));
  const [state, setState] = useState<State>({ at: "checking" });
  const look = useCallback(() => {
    api.discover().then(({ mode, officer }) => setState(officer ? { at: "in", mode, officer } : { at: "out", mode }), () => setState({ at: "unreachable" }));
  }, [api]);
  useEffect(look, [look]);
  useEffect(() => {
    api.whenSignedOut(() => setState((s) => (s.at === "in" ? { at: "out", mode: s.mode, message: "Your sign-in has ended. Sign in again." } : s)));
  }, [api]);

  if (state.at === "checking") return <Screen title="VIGILVOICE Officer"><Loading>Connecting…</Loading></Screen>;
  if (state.at === "unreachable")
    return <Screen title="VIGILVOICE Officer" footer={<Button label="Try again" onPress={() => { setState({ at: "checking" }); look(); }} />}>
      <Notice tone="bad" urgent>The VIGILVOICE service cannot be reached.</Notice></Screen>;
  if (state.at === "out") return <SignIn api={api} mode={state.mode} message={state.message} onIn={(officer) => setState({ at: "in", mode: state.mode, officer })} />;
  const { mode, officer } = state;
  const leave = (message?: string) => {
    api.signOut(mode).then(() => setState({ at: "out", mode, message }), (e) =>
      setState({ at: "out", mode, message: e instanceof ApiError && e.status === 401 ? message : "Signed out here, but the server did not confirm it. Its session ends after 15 minutes without use." }));
  };
  return <SignedIn api={api} officer={officer} onLeave={leave} />;
}

function SignIn({ api, mode, message, onIn }: { api: OfficerApi; mode: Mode; message?: string; onIn: (o: Officer) => void }) {
  const [staffNo, setStaffNo] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState(message ?? null);
  const go = async () => {
    setBusy(true);
    setProblem(null);
    try {
      onIn(await api.signIn(mode, staffNo.trim(), password));
    } catch (e) {
      setPassword("");
      setBusy(false);
      setProblem(mode === "development" && e instanceof ApiError && e.status === 401 ? "No active officer has this staff number." : said(e));
    }
  };
  return (
    <Screen title="VIGILVOICE Officer" footer={<Button label="Sign in" busy={busy} disabled={!staffNo.trim() || (mode === "password" && !password)} onPress={() => void go()} />}>
      {mode === "development" ? <Notice tone="warn">Development sign-in: this backend has no password check yet. It works only on the same machine.</Notice> : null}
      {problem ? <Notice tone="bad" urgent testID="problem">{problem}</Notice> : null}
      <Field label="Staff number" value={staffNo} onChangeText={setStaffNo} autoCapitalize="characters" maxLength={64} />
      {mode === "password" ? <Field label="Password" value={password} onChangeText={setPassword} secureTextEntry maxLength={128} onSubmitEditing={() => void go()} /> : null}
    </Screen>
  );
}

type Tab = "alerts" | "incidents";
function SignedIn({ api, officer, onLeave }: { api: OfficerApi; officer: Officer; onLeave: (message?: string) => void }) {
  const may = MAY.includes(officer.role);
  const [tab, setTab] = useState<Tab>("alerts");
  const [open, setOpen] = useState<string | null>(null);
  const [feed, setFeed] = useState<FeedState>("connecting");
  const [fresh, setFresh] = useState(0); // counts up when the lists should be read again
  const [waiting, setWaiting] = useState<Event_[]>([]);
  const banner = waiting[0];
  const later = () => setWaiting((w) => w.slice(1));
  const used = useRef(0);
  const touch = () => { used.current = Date.now(); };
  useEffect(touch, []);
  useEvery(10_000, () => { if (Date.now() - used.current > IDLE_MS) onLeave("You were signed out because the app was not used."); });
  useEffect(() => {
    if (!may) return;
    const f = new Feed(api, {
      state: setFeed, refresh: () => setFresh((n) => n + 1),
      event: (e) => { setFresh((n) => n + 1); setWaiting((w) => waitingAfter(w, e)); },
    });
    f.start();
    const seen = AppState.addEventListener("change", (now) => { if (now === "background") f.stop(); else if (now === "active") { f.stop(); f.start(); } });
    return () => { seen.remove(); f.stop(); };
  }, [api, may]);

  const out = <Button kind="bar" label="Sign out" onPress={() => onLeave()} />;
  const who = `${officer.name ?? officer.staffNo}, ${officer.role}`;
  if (!may)
    return <Screen title="VIGILVOICE Officer" right={out}><T look="small">{who}</T><Notice>This app shows alerts to monitors and supervisors. Use the dashboard for your role.</Notice></Screen>;
  return (
    <View style={{ flex: 1 }} onTouchStart={touch} onPointerDown={touch}>
      <Screen title={open ? "Alert" : tab === "alerts" ? "Alerts" : "Incidents"} right={out} footer={<Row>
        <Button grow kind="plain" selected={tab === "alerts"} label="Alerts" onPress={() => { setOpen(null); setTab("alerts"); }} />
        <Button grow kind="plain" selected={tab === "incidents"} label="Incidents" onPress={() => { setOpen(null); setTab("incidents"); }} />
      </Row>}>
        <T look="small">{who}</T>
        <T look="small" role="status" testID="feed" tint={feed === "live" ? color.good : color.goldInk}>
          {feed === "live" ? "Live updates on" : feed === "connecting" ? "Connecting…" : "No live connection. Checking every 15 seconds."}</T>
        {banner?.alertId ? (
          <View role="alert" style={styles.banner}>
            <T look="heading" tint={color.red}>{`New ${banner.severity} alert: ${category(banner.category ?? "other")}`}</T>
            {waiting.length > 1 ? <T look="small" tint={color.red}>{`${waiting.length - 1} more waiting`}</T> : null}
            <Row><Button grow label="Open" onPress={() => { setOpen(banner.alertId!); setTab("alerts"); later(); }} />
              <Button grow kind="plain" label="Later" onPress={later} /></Row>
          </View>
        ) : null}
        {open ? <OneAlert key={open} api={api} id={open} fresh={fresh} onBack={() => setOpen(null)} />
          : tab === "alerts" ? <Alerts api={api} fresh={fresh} onOpen={setOpen} /> : <Incidents api={api} fresh={fresh} />}
      </Screen>
    </View>
  );
}

function Chip({ label, on, onPress }: { label: string; on: boolean; onPress: () => void }) {
  return <Pressable role="checkbox" aria-checked={on} aria-label={label} onPress={onPress} style={[styles.chip, on && { backgroundColor: color.primary, borderColor: color.primary }]}>
    <T look="small" tint={on ? "#fff" : color.primary}>{label}</T></Pressable>;
}

function Alerts({ api, fresh, onOpen }: { api: OfficerApi; fresh: number; onOpen: (id: string) => void }) {
  const [severity, setSeverity] = useState<Severity[]>([]);
  const [waiting, setWaiting] = useState(true);
  const [data, setData] = useState<{ alerts: Alert[]; next: string | null; notice: string } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let current = true;
    api.alerts({ severity, status: waiting ? WAITING : [] }).then(
      (r) => { if (current) { setData({ alerts: r.alerts, next: r.nextCursor, notice: r.notice }); setProblem(null); } },
      (e) => { if (current) setProblem(said(e)); });
    return () => { current = false; };
  }, [api, severity, waiting, fresh]);
  const more = async () => {
    if (!data?.next) return;
    try {
      const r = await api.alerts({ severity, status: waiting ? WAITING : [], cursor: data.next });
      setData({ ...data, alerts: [...data.alerts, ...r.alerts.filter((a) => !data.alerts.some((b) => b.alertId === a.alertId))], next: r.nextCursor });
    } catch (e) { setProblem(said(e)); }
  };
  return <>
    <View style={styles.chips}>
      <Chip label="Waiting for a decision" on={waiting} onPress={() => setWaiting(!waiting)} />
      {SEVERITIES.map((s) => <Chip key={s} label={words(s)} on={severity.includes(s)} onPress={() => setSeverity(severity.includes(s) ? severity.filter((x) => x !== s) : [...severity, s])} />)}
    </View>
    {problem ? <Notice tone="bad" urgent>{problem}</Notice> : null}
    {data === null ? (problem ? null : <Loading>Reading alerts…</Loading>) : data.alerts.length === 0 ? <Notice>No alerts match.</Notice> : <>
      <T look="small">{data.notice}</T>
      {data.alerts.map((a) => (
        <Pressable key={a.alertId} role="button" aria-label={`${words(a.severity)}, ${category(a.category)}, ${words(a.status)}, ${when(a.createdAt)}`} onPress={() => onOpen(a.alertId)}
          style={({ pressed }) => [styles.item, { borderLeftColor: TONE[a.severity], opacity: pressed ? 0.8 : 1 }]}>
          <T look="small" tint={TONE[a.severity]}>{`${words(a.severity)} · ${a.source === "help_button" ? "Help button" : "AI indicator"}`}</T>
          <T look="heading">{category(a.category)}</T>
          <T look="small">{`${words(a.status)} · ${when(a.createdAt)}`}</T>
        </Pressable>
      ))}
      {data.next ? <Button kind="plain" label="Show more" onPress={() => void more()} /> : null}
    </>}
  </>;
}

const CLOSED = { confirmed: "An officer confirmed the concern", unclear: "An officer could not decide", false_alarm: "An officer found no concern" };
function OneAlert({ api, id, fresh, onBack }: { api: OfficerApi; id: string; fresh: number; onBack: () => void }) {
  const [a, setA] = useState<AlertDetail | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [again, setAgain] = useState(0);
  useEffect(() => {
    let current = true;
    api.alert(id).then((r) => { if (current) { setA(r); setProblem(null); } }, (e) => { if (current) setProblem(said(e)); });
    return () => { current = false; };
  }, [api, id, fresh, again]);
  const acknowledge = async () => {
    setAsking(false);
    setBusy(true);
    try { await api.acknowledge(id); } catch (e) { setProblem(said(e)); }
    setBusy(false);
    setAgain((n) => n + 1);
  };
  return <>
    <Button kind="plain" icon="back" label="Back" onPress={onBack} />
    {problem ? <Notice tone="bad" urgent>{problem}</Notice> : null}
    {a === null ? (problem ? null : <Loading>Reading the alert…</Loading>) : <>
      <Card>
        <T look="small" tint={TONE[a.severity]}>{`${words(a.severity)} · ${a.source === "help_button" ? "Help button" : "AI indicator"}`}</T>
        <T look="title" role="heading">{category(a.category)}</T>
        <T testID="status">{words(a.status)}</T>
        <T look="small">{`Raised ${when(a.createdAt)}`}</T>
        {a.acknowledgedAt ? <T look="small">{`Acknowledged ${when(a.acknowledgedAt)}`}</T> : null}
        {a.closure ? <T look="small">{`${CLOSED[a.closure.assessment]}, ${when(a.closure.closedAt)}`}</T> : null}
        {a.incidentIds.length ? <T look="small">{`Linked to ${a.incidentIds.length} incident${a.incidentIds.length > 1 ? "s" : ""}`}</T> : null}
      </Card>
      {a.finding ? <Card>
        <T look="heading" role="heading">Why the AI raised it</T>
        <T>{a.finding.explanation}</T>
        {a.finding.innocentReading ? <><T look="heading" role="heading">It could also be harmless</T><T>{a.finding.innocentReading}</T></> : null}
        {a.finding.transcriptIncomplete ? <T look="small">Part of the transcript is missing.</T> : null}
      </Card> : <Notice>The prisoner pressed the help button. This is not an AI finding.</Notice>}
      {a.status === "open" ? <Button label="Acknowledge and take it" busy={busy} onPress={() => setAsking(true)} /> : null}
      <T look="small">{a.notice} Read the evidence and record a decision on the dashboard.</T>
      <Ask open={asking} title="Acknowledge this alert?" yes="Acknowledge" no="Not now" onNo={() => setAsking(false)} onYes={() => void acknowledge()}>It will show that you have seen it and are taking it. It is not a decision about anyone.</Ask>
    </>}
  </>;
}

const STATE_TONE: Record<Incident["status"], Tone> = { open: "warn", in_progress: "info", resolved: "good", closed: "info" };
function Incidents({ api, fresh }: { api: OfficerApi; fresh: number }) {
  const [list, setList] = useState<Incident[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let current = true;
    api.incidents().then((r) => { if (current) { setList(r.incidents); setProblem(null); } }, (e) => { if (current) setProblem(said(e)); });
    return () => { current = false; };
  }, [api, fresh]);
  if (problem) return <Notice tone="bad" urgent>{problem}</Notice>;
  if (list === null) return <Loading>Reading incidents…</Loading>;
  if (list.length === 0) return <Notice>There are no incidents.</Notice>;
  return <>{list.map((i) => (
    <Card key={i.incidentId}>
      <T look="heading">{i.title}</T>
      <T look="small">{`${words(i.severity)} · ${category(i.category)} · opened ${when(i.createdAt)}`}</T>
      <Notice tone={STATE_TONE[i.status]}>{words(i.status)}</Notice>
    </Card>
  ))}</>;
}

const styles = StyleSheet.create({
  chips: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  chip: { minHeight: 44, justifyContent: "center", paddingHorizontal: 14, borderRadius: 22, borderWidth: 1, borderColor: color.edge, backgroundColor: color.card },
  item: { backgroundColor: color.card, borderWidth: 1, borderColor: color.line, borderLeftWidth: 5, borderRadius: 8, padding: 14, gap: 2 },
  banner: { backgroundColor: color.redSoft, borderColor: color.red, borderWidth: 1, borderRadius: 8, padding: 14, gap: 10 },
});
