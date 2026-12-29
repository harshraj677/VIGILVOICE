import { activateKeepAwakeAsync, deactivateKeepAwake } from "expo-keep-awake";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { AppState, BackHandler, View } from "react-native";
import { Ask, Button, Card, clock, Icon, Loading, Notice, Row, Screen, T, type Tone, useEvery } from "@/ui";
import { color } from "@/theme";
import type { Call, CallState } from "./call";
import { say, useSpoken } from "./speech";
import { LANGUAGES, type Lang, pick, PROBLEMS, REASONS, relation, WORDS } from "./words";

const IDLE_MS = 120_000;
const CLEAR_MS = 20_000;

export function CallScreens({ call, lang, onOver }: { call: Call; lang: Lang; onOver: (sessionEnded: boolean, called: boolean) => void }) {
  const s = useSyncExternalStore(call.subscribe, call.get, call.get);
  useEffect(() => { // a convenience: the call goes on without it
    const awake = activateKeepAwakeAsync("call").then(() => true, () => false);
    return () => { void awake.then((on) => (on ? deactivateKeepAwake("call") : undefined)).catch(() => {}); };
  }, []);
  useEffect(() => {
    const seen = AppState.addEventListener("change", (now) => {
      if (now === "background") void call.leftScreen();
      else if (now === "active") call.returned();
    });
    const back = BackHandler.addEventListener("hardwareBackPress", () => true); // End call is the only way out
    return () => { seen.remove(); back.remove(); };
  }, [call]);

  // Someone who went back before anyone answered has no ended call to read about.
  const wentBack = s.end?.reason === "you" && s.end.confirmed && s.startedAt === null;
  const over = useRef(onOver);
  useEffect(() => { over.current = onOver; });
  useEffect(() => { if (wentBack) over.current(false, false); }, [wentBack]);

  if (wentBack) return <Screen title="VIGILVOICE"><Loading>…</Loading></Screen>;
  if (s.phase === "ended" && s.end) return <Ended s={s} lang={lang} onDone={() => onOver(s.end?.reason === "session", s.startedAt !== null)} />;
  if (s.phase === "requesting" || s.phase === "notice") return <Before call={call} s={s} lang={lang} />;
  return <Talking call={call} s={s} lang={lang} />;
}

function Before({ call, s, lang }: { call: Call; s: CallState; lang: Lang }) {
  const w = WORDS[lang];
  const name = relation(s.contact.relation, lang);
  const leave = () => void call.finish("you");
  if (s.phase === "requesting")
    return (
      <Screen title={name} footer={s.problem
        ? <><Button label={w.again} onPress={() => void call.request()} /><Button kind="plain" icon="back" label={w.back} onPress={leave} /></>
        : <Button kind="plain" icon="back" label={w.back} onPress={leave} />}>
        {s.problem ? <Notice tone="bad" urgent>{pick(PROBLEMS[s.problem], lang)}</Notice> : <Loading>{w.preparing}</Loading>}
      </Screen>
    );
  return <MonitoringNotice key={String(s.monitored)} call={call} s={s} lang={lang} name={name} leave={leave} />;
}

/** The wording follows what the server said about this call, not what the contact list said. */
function MonitoringNotice({ call, s, lang, name, leave }: { call: Call; s: CallState; lang: Lang; name: string; leave: () => void }) {
  const w = WORDS[lang];
  const text = s.monitored ? w.notice : w.privateNotice;
  const { heard, silent, again } = useSpoken(text, LANGUAGES[lang][1]);
  useEffect(() => {
    const timer = setTimeout(() => void call.finish("you"), IDLE_MS);
    return () => clearTimeout(timer);
  }, [call]);
  return (
    <Screen title={name} footer={<>
      <Button icon="phone" label={heard ? w.call : w.wait} disabled={!heard} onPress={() => void call.accept()} />
      <Button kind="plain" icon="back" label={w.back} onPress={leave} />
    </>}>
      {s.problem ? <Notice tone="bad" urgent>{pick(PROBLEMS[s.problem], lang)}</Notice> : null}
      <Card>
        <Icon name={s.monitored ? "mic" : "lock"} size={36} tint={s.monitored ? color.high : color.good} />
        <T look="title" role="heading">{s.monitored ? w.noticeTitle : w.privateTitle}</T>
        <T testID="notice">{text}</T>
        {silent ? null : <Button kind="plain" icon="speaker" label={w.listen} onPress={again} />}
      </Card>
      <T look="small">{w.mic}</T>
    </Screen>
  );
}

/** Only `monitored` from the server may say that monitoring works. */
function monitoringLine(s: CallState, lang: Lang): [Tone, string] {
  const w = WORDS[lang];
  if (s.monitoring === "private" || s.monitored === false) return ["good", w.private];
  if (s.monitoring === "monitored" && s.micStarted) return ["good", s.muted ? w.recorded : w.monitored];
  if (s.monitoring === "unknown" && s.endsAt !== null) return ["bad", w.unknown];
  return ["warn", w.hold];
}

function Talking({ call, s, lang }: { call: Call; s: CallState; lang: Lang }) {
  const w = WORDS[lang];
  const language = LANGUAGES[lang][1];
  const [now, setNow] = useState(() => Date.now());
  const [asking, setAsking] = useState(false);
  useEvery(500, () => setNow(Date.now()));
  const left = s.endsAt === null ? null : Math.max(0, Math.round((s.endsAt - now) / 1000));
  const nearEnd = left !== null && left <= 60;
  const [tone, line] = monitoringLine(s, lang);
  const broken = s.link === "reconnecting";

  // Spoken as well as shown, once for each change.
  const spoken = useRef("");
  const message = broken ? w.reconnecting : nearEnd ? w.oneMinute : s.help === "sent" ? w.helpSent : s.help === "failed" ? w.helpFailed : "";
  useEffect(() => {
    if (message && message !== spoken.current) say(message, language);
    spoken.current = message;
  }, [message, language]);

  const joining = s.phase === "connecting";
  const status = s.phase === "ending" ? w.ending : joining ? w.calling : s.otherSide === "waiting" ? w.waitingOther : s.otherSide === "left" ? w.left : null;
  const quality = broken || s.quality === "lost" ? w.lost : s.quality === "good" ? w.good : s.quality === "poor" ? w.poor : null;
  return (
    <Screen title={relation(s.contact.relation, lang)} footer={<>
      <Row>
        <Button grow kind="plain" selected={s.muted} icon={s.muted ? "micOff" : "mic"} label={s.muted ? w.unmute : w.mute}
          disabled={s.phase !== "talking" || !s.micStarted} onPress={() => void call.mute(!s.muted)} />
        {s.speaker === null ? null : <Button grow kind="plain" selected={s.speaker} icon="speaker" label={w.loud} disabled={s.phase !== "talking"} onPress={() => void call.speaker(!s.speaker)} />}
      </Row>
      <Button kind="help" icon="help" label={w.help} busy={s.help === "sending"} disabled={s.help === "sent" || s.phase !== "talking"} onPress={() => setAsking(true)} />
      <Button kind="danger" icon="phone" label={w.end} busy={s.phase === "ending"} onPress={() => void call.finish("you")} />
    </>}>
      <Notice tone={tone} testID="monitoring">{line}</Notice>
      {broken ? <Notice tone="bad" urgent>{w.reconnecting}</Notice> : null}
      {s.muted && s.monitored ? <Notice tone="warn">{w.muteEnds}</Notice> : null}
      {s.mutedBecause ? <Notice tone="warn" urgent>{s.mutedBecause === "away" ? w.away : w.micLost}</Notice> : null}
      <View style={{ alignItems: "center", gap: 6, paddingVertical: 12 }}>
        <Icon name="person" size={52} tint={color.primary} />
        <T look="small">{`${w.number4} ${s.contact.phoneEnding}`}</T>
        {status ? <T look="heading" center role="status">{status}</T> : null}
        <T look="big" testID="timer">{clock(s.startedAt ? Math.max(0, Math.floor((now - s.startedAt) / 1000)) : 0)}</T>
        {left === null ? null : <T look="small" tint={nearEnd ? color.red : undefined}>{nearEnd ? w.oneMinute : `${w.timeLeft} ${clock(left)}`}</T>}
        <T look="small" testID="mic">{s.phase !== "talking" || !s.micStarted || s.muted ? w.micOff : w.micOn}</T>
        {quality ? <T look="small">{quality}</T> : null}
      </View>
      {s.help === "idle" ? null : <Notice tone={s.help === "failed" ? "bad" : s.help === "sent" ? "good" : "info"} urgent testID="help">
        {s.help === "failed" ? w.helpFailed : s.help === "sent" ? w.helpSent : w.helpSending}</Notice>}
      <Ask open={asking} title={w.helpAsk} yes={w.helpYes} no={w.helpNo} onNo={() => setAsking(false)} onYes={() => { setAsking(false); void call.help(); }}>{w.helpAskText}</Ask>
    </Screen>
  );
}

function Ended({ s, lang, onDone }: { s: CallState; lang: Lang; onDone: () => void }) {
  const w = WORDS[lang];
  const end = s.end!;
  const done = useRef(onDone);
  useEffect(() => { done.current = onDone; });
  useEffect(() => {
    const timer = setTimeout(() => done.current(), CLEAR_MS);
    return () => clearTimeout(timer);
  }, []);
  return (
    <Screen title={w.ended} footer={<Button icon="check" label={w.done} onPress={onDone} />}>
      <Card>
        <T look="title" role="heading">{w.ended}</T>
        <T testID="reason">{pick(REASONS[end.reason], lang)}</T>
        {end.seconds === null ? <T>{w.notConnected}</T> : <><T look="small">{w.talked}</T><T look="big" testID="duration">{clock(end.seconds)}</T></>}
      </Card>
      {end.confirmed ? null : <Notice tone="bad" urgent>{w.unconfirmed}</Notice>}
      <T look="small" center>{w.clears}</T>
    </Screen>
  );
}
