import { randomUUID } from "expo-crypto";
import { useCallback, useEffect, useRef, useState } from "react";
import { Pressable, StyleSheet, View } from "react-native";
import type { Contact, DeviceApi } from "@/api/device";
import { ApiError } from "@/api/http";
import { hints, makeApi, makeMedia } from "@/backend";
import type { Media } from "@/media/types";
import { deviceStore } from "@/store";
import { color } from "@/theme";
import { Ask, Button, Field, Icon, Loading, Notice, Row, Screen, T, useEvery } from "@/ui";
import { Call } from "./call";
import { CallScreens } from "./CallScreens";
import { LANGUAGES, type Lang, relation, type Words, WORDS } from "./words";

const IDLE_S = 120;
type View_ =
  | { at: "loading" }
  | { at: "register" }
  | { at: "start"; message?: keyof Words }
  | { at: "contacts"; contacts: Contact[]; until: number }
  | { at: "call"; call: Call; contacts: Contact[]; until: number };

export function CallingApp({ api: given, media: givenMedia }: { api?: DeviceApi; media?: Media }) {
  const [api] = useState<DeviceApi>(() => given ?? makeApi());
  const [media] = useState<Media>(() => givenMedia ?? makeMedia());
  const [view, setView] = useState<View_>({ at: "loading" });
  const [lang, setLang] = useState<Lang>("kn");

  useEffect(() => {
    void deviceStore.read().then((device) => {
      api.use(device);
      setView({ at: device ? "start" : "register" });
    });
  }, [api]);

  /** Everything about the last person goes: contacts, call, session and language. */
  const reset = useCallback((message?: keyof Words) => {
    void api.signOut().catch(() => {}); // the server also ends the session by its own clock
    setLang("kn");
    setView({ at: "start", message });
  }, [api]);

  const choose = (contact: Contact, contacts: Contact[], until: number) => {
    const call = new Call(api, media, contact, randomUUID);
    setView({ at: "call", call, contacts, until });
    void call.request();
  };

  switch (view.at) {
    case "loading": return <Screen title="VIGILVOICE"><Loading>…</Loading></Screen>;
    case "register": return <Register api={api} onDone={() => setView({ at: "start" })} />;
    case "start": return <Start api={api} lang={lang} setLang={setLang} message={view.message}
      onRemoved={() => { void deviceStore.clear(); api.use(null); setView({ at: "register" }); }}
      onSignedIn={(contacts, seconds) => setView({ at: "contacts", contacts, until: Date.now() + seconds * 1000 })} />;
    case "contacts": return <Contacts api={api} lang={lang} contacts={view.contacts} until={view.until} onLeave={reset}
      onChoose={(c) => choose(c, view.contacts, view.until)} />;
    case "call": return <CallScreens call={view.call} lang={lang} onOver={(sessionEnded, called) => {
      // Someone who went back before calling may choose again. After a call the device is cleared.
      if (called || sessionEnded || view.call.get().end?.reason !== "you") reset(sessionEnded ? "expired" : undefined);
      else setView({ at: "contacts", contacts: view.contacts, until: view.until });
    }} />;
  }
}

/** Once, by staff, when the device is installed. In English: it is not for the caller. */
function Register({ api, onDone }: { api: DeviceApi; onDone: () => void }) {
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const go = async () => {
    setBusy(true);
    setProblem(null);
    try {
      const device = await api.enrol(code.trim());
      await deviceStore.save(device);
      api.use(device);
      onDone();
    } catch (e) {
      setCode("");
      setProblem(e instanceof ApiError && (e.status === 401 || e.status === 429) ? e.message : "The service cannot be reached. Check that it is running.");
      setBusy(false);
    }
  };
  return (
    <Screen title="Register this device" footer={<Button label="Register" busy={busy} disabled={!code.trim()} onPress={() => void go()} />}>
      <T>For staff. Enter the device code once. It lets this device ask for a sign-in, and gives no access to calls.</T>
      {hints ? <Notice>{`Demo device code: ${hints.code}`}</Notice> : null}
      <Field label="Device code" value={code} onChangeText={setCode} inputMode="numeric" maxLength={32} onSubmitEditing={() => void go()} />
      {problem ? <Notice tone="bad" urgent>{problem}</Notice> : null}
    </Screen>
  );
}

function useReachable(api: DeviceApi) {
  const [ok, setOk] = useState<boolean | null>(null);
  const look = useCallback(() => { void api.ready().then(setOk); }, [api]);
  useEffect(look, [look]);
  useEvery(10_000, look);
  return ok;
}
function Reach({ ok, w }: { ok: boolean | null; w: Words }) {
  if (ok === null) return null;
  return ok ? <T look="small" center role="status">{w.ready}</T> : <Notice tone="bad" urgent>{w.notReady}</Notice>;
}
function HelpHere({ w }: { w: Words }) {
  const [open, setOpen] = useState(false);
  return <>
    <Button kind="help" icon="help" label={w.helpHere} onPress={() => setOpen(true)} />
    <Ask open={open} title={w.helpTitle} no={w.close} onNo={() => setOpen(false)}>{w.helpNow}</Ask>
  </>;
}

function Start({ api, lang, setLang, message, onSignedIn, onRemoved }: {
  api: DeviceApi; lang: Lang; setLang: (l: Lang) => void; message?: keyof Words; onSignedIn: (c: Contact[], seconds: number) => void; onRemoved: () => void;
}) {
  const w = WORDS[lang];
  const reach = useReachable(api);
  const [number, setNumber] = useState("");
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<keyof Words | null>(message ?? null);
  // Nobody finishes: the next person must not find half a sign-in.
  useEffect(() => {
    if (!number && !pin) return;
    const timer = setTimeout(() => { setNumber(""); setPin(""); }, 60_000);
    return () => clearTimeout(timer);
  }, [number, pin]);
  const go = async () => {
    setBusy(true);
    setProblem(null);
    try {
      const s = await api.signIn(number.trim(), pin);
      onSignedIn(s.contacts, s.expiresInSeconds ?? 900);
    } catch (e) {
      setPin("");
      setBusy(false);
      const code = e instanceof ApiError ? e.code : null;
      const status = e instanceof ApiError ? e.status : 0;
      if (code === "device_unknown") return onRemoved();
      setProblem(status === 429 ? "locked" : status === 401 ? "badPin" : "offline");
    }
  };
  const press = (key: string) => { setProblem(null); setPin((p) => (key === "" ? p.slice(0, -1) : (p + key).slice(0, 8))); };
  return (
    <Screen title="VIGILVOICE" footer={<>
      <Button label={w.signIn} busy={busy} disabled={!number.trim() || pin.length < 4} onPress={() => void go()} />
      <HelpHere w={w} />
    </>}>
      <Row>{(Object.keys(LANGUAGES) as Lang[]).map((l) =>
        <Button key={l} grow kind="plain" selected={l === lang} label={LANGUAGES[l][0]} onPress={() => setLang(l)} />)}</Row>
      {hints ? <Notice>{`Demo: number ${hints.prisonerNo}, PIN ${hints.pin}`}</Notice> : null}
      {problem ? <Notice tone="bad" urgent testID="problem">{w[problem]}</Notice> : null}
      <Field label={w.number} value={number} onChangeText={setNumber} autoCapitalize="characters" maxLength={32} />
      <Field label={w.pin} value={pin} secureTextEntry showSoftInputOnFocus={false} inputMode="numeric" maxLength={8} onChangeText={(t) => setPin(t.replace(/\D/g, ""))} />
      <Keypad onPress={press} erase={w.erase} />
      <Reach ok={reach} w={w} />
    </Screen>
  );
}

/** For the PIN. There is no way to type a telephone number in this app. */
function Keypad({ onPress, erase }: { onPress: (key: string) => void; erase: string }) {
  return (
    <View style={{ gap: 8 }}>
      {[["1", "2", "3"], ["4", "5", "6"], ["7", "8", "9"], ["", "0", "back"]].map((line, i) => (
        <Row key={i}>{line.map((key) => key === "" ? <View key="none" style={{ flex: 1 }} /> : (
          <Pressable key={key} role="button" aria-label={key === "back" ? erase : key} onPress={() => onPress(key === "back" ? "" : key)}
            style={({ pressed }) => [styles.key, pressed && { backgroundColor: color.tint }]}>
            {key === "back" ? <Icon name="back" /> : <T look="heading">{key}</T>}
          </Pressable>))}</Row>
      ))}
    </View>
  );
}

function Contacts({ api, lang, contacts, until, onChoose, onLeave }: {
  api: DeviceApi; lang: Lang; contacts: Contact[]; until: number; onChoose: (c: Contact) => void; onLeave: (message?: keyof Words) => void;
}) {
  const w = WORDS[lang];
  const reach = useReachable(api);
  const touched = useRef(0);
  useEffect(() => { touched.current = Date.now(); }, []);
  useEvery(1000, () => {
    if (Date.now() > until) onLeave("expired");
    else if (Date.now() - touched.current > IDLE_S * 1000) onLeave("idle");
  });
  return (
    <View style={{ flex: 1 }} onTouchStart={() => { touched.current = Date.now(); }}>
      <Screen title={w.who} right={<Button kind="bar" label={w.signOut} onPress={() => onLeave()} />} footer={<HelpHere w={w} />}>
        <Reach ok={reach} w={w} />
        {contacts.length === 0 ? <Notice tone="warn">{w.noContacts}</Notice> : contacts.map((c) => (
          <Pressable key={c.contactId} role="button" aria-label={`${w.call}: ${relation(c.relation, lang)}`} disabled={reach === false} onPress={() => onChoose(c)}
            style={({ pressed }) => [styles.contact, { opacity: reach === false ? 0.5 : pressed ? 0.8 : 1 }]}>
            <Icon name={c.private ? "lock" : "person"} size={36} tint={c.private ? color.good : color.primary} />
            <View style={{ flex: 1 }}>
              <T look="heading">{relation(c.relation, lang)}</T>
              <T look="small">{`${w.number4} ${c.phoneEnding}`}</T>
              <T look="small" tint={c.private ? color.good : color.high}>{c.private ? w.private : w.recorded}</T>
            </View>
            <Icon name="phone" size={28} tint={color.primary} />
          </Pressable>
        ))}
      </Screen>
    </View>
  );
}

const styles = StyleSheet.create({
  key: { flex: 1, minHeight: 60, borderRadius: 8, borderWidth: 1, borderColor: color.edge, backgroundColor: color.card, alignItems: "center", justifyContent: "center" },
  contact: { flexDirection: "row", alignItems: "center", gap: 14, minHeight: 92, padding: 16, borderRadius: 8, borderWidth: 1, borderColor: color.edge, backgroundColor: color.card },
});
