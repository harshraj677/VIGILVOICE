"use client";
import { createContext, useCallback, useContext, useEffect, useEffectEvent, useMemo, useRef, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { alerts, live, spoken } from "@/lib/api/endpoints";
import type { Assignee, LiveEvent, LiveHealth } from "@/lib/api/types";
import { EventGate, bringsWords, noticesAfter, retryDelay, sounds, type Notice } from "@/lib/live-core";
import { useWords } from "@/lib/language";
import { useListWords } from "@/lib/list-words";
import { reviews } from "@/lib/rules";
import { useOfficer } from "@/lib/session";
import { versionProblem } from "@/lib/version";
import { chime, unlockSound } from "@/lib/sound";
import { useLoad } from "@/lib/use-load";

/** `off`: this role sees totals only, so no alert or call is sent to it. */
export type Connection = "connecting" | "online" | "reconnecting" | "refused" | "off";
interface Live {
  connection: Connection;
  /** Rises after every (re)connection: events may have been missed, so lists read again. */
  epoch: number;
  subscribe: (fn: (e: LiveEvent) => void) => () => void;
  notices: Notice[];
  hideNotice: (alertId: string) => void;
  sound: boolean;
  setSound: (on: boolean) => void;
  health: LiveHealth | null;
  healthError: ApiError | null;
  /** What an operator must restart, or null. */
  outdated: string | null;
  officers: Assignee[];
  nameOf: (officerId: string) => string;
}
const Context = createContext<Live | null>(null);
const SOUND_KEY = "vigilvoice.sound";
const SILENCE_MS = 25_000; // the backend pings after 10 quiet seconds

export function LiveProvider({ children }: { children: React.ReactNode }) {
  const me = useOfficer();
  const { lang, t } = useWords();
  const on = reviews(me.role);
  const [connection, setConnection] = useState<Connection>(on ? "connecting" : "off");
  const [epoch, setEpoch] = useState(0);
  const [notices, setNotices] = useState<Notice[]>([]);
  const [sound, setSoundState] = useState(() => typeof window !== "undefined" && localStorage.getItem(SOUND_KEY) === "on");
  const [subscribers] = useState(() => new Set<(e: LiveEvent) => void>());
  const alerted = useRef(new Set<string>()); // urgent alerts already shown, across reconnections

  const showWords = async (detectionId: string) => {
    const { alerts: [found] } = await alerts.list({ detectionId, quotes: "true", limit: 1, ...spoken(lang) });
    if (found) setNotices((n) => n.map((x) => (x.alertId === found.alertId ? { ...x, startMs: found.startMs, preview: found.preview } : x)));
  };
  const announce = useEffectEvent((e: LiveEvent) => {
    setNotices((n) => noticesAfter(n, e));
    if (sounds(e) && e.alertId) {
      alerted.current.add(e.alertId);
      if (sound) chime(e.severity === "critical");
    }
    subscribers.forEach((fn) => fn(e));
    // The banner is up at once. The words said, which events never carry, follow it.
    if (e.detectionId && bringsWords(e)) showWords(e.detectionId).catch(() => {}); // the banner still opens the alert
  });

  // Urgent alerts that nobody took up while this screen was closed or disconnected.
  const catchUp = useEffectEvent(async () => {
    const { alerts: rows } = await alerts.list({ status: "open", severity: ["critical", "high"], sort: "urgent", limit: 20, quotes: "true", ...spoken(lang) });
    const missed = rows.filter((a) => !alerted.current.has(a.alertId));
    missed.forEach((a) => alerted.current.add(a.alertId));
    const open = new Set(rows.map((a) => a.alertId));
    setNotices((n) => {
      const kept = n.filter((x) => open.has(x.alertId) || rows.length === 20);
      const have = new Set(kept.map((x) => x.alertId));
      return [...missed.filter((a) => !have.has(a.alertId)), ...kept]
        .sort((a, b) => Number(b.severity === "critical") - Number(a.severity === "critical"));
    });
    if (missed.length && sound) chime(missed.some((a) => a.severity === "critical"));
  });

  // The words of the banners that are up, once the officer chooses another language or a translation has come.
  const readNotices = () => {
    if (!notices.length) return;
    alerts.list({ status: "open", severity: ["critical", "high"], sort: "urgent", limit: 20, quotes: "true", ...spoken(lang) })
      .then(({ alerts: rows }) => setNotices((n) => n.map((x) => ({ ...x, preview: rows.find((a) => a.alertId === x.alertId)?.preview ?? x.preview }))))
      .catch(() => {}); // the banner stays as it was
  };
  const again = useEffectEvent(readNotices);
  useEffect(() => { again(); }, [lang]);
  useListWords(notices, readNotices);

  useEffect(() => {
    if (!on) return;
    const gate = new EventGate();
    let socket: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout>;
    let quiet: ReturnType<typeof setTimeout>;
    let attempt = 0;
    let stopped = false;

    const again = (refused: boolean, soon = false) => {
      if (stopped) return;
      setConnection(refused ? "refused" : "reconnecting");
      clearTimeout(timer);
      timer = setTimeout(connect, soon ? 0 : retryDelay(refused ? 5 : attempt++));
    };
    async function connect() {
      let ticket: string;
      try {
        ({ ticket } = await live.ticket());
      } catch (e) {
        if (!(e instanceof ApiError && e.status === 401)) again(e instanceof ApiError && e.status === 403);
        return;
      }
      if (stopped) return;
      const url = new URL("/v1/live/events", window.location.href);
      url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
      if (gate.last !== null) url.searchParams.set("after", String(gate.last));
      const ws = socket = new WebSocket(url);
      let greeted = false;
      const listen = () => { clearTimeout(quiet); quiet = setTimeout(() => ws.close(), SILENCE_MS); };
      ws.onopen = () => { ws.send(JSON.stringify({ type: "auth", ticket })); listen(); };
      ws.onmessage = (m) => {
        if (ws !== socket) return;
        listen();
        let event: LiveEvent;
        try { event = JSON.parse(String(m.data)); } catch { return; }
        if (!gate.accept(event)) return;
        if (event.type === "hello") {
          greeted = true;
          attempt = 0;
          setConnection("online");
          setEpoch((n) => n + 1);
          catchUp().catch(() => {}); // the alert screens show their own errors
          return;
        }
        if (event.type !== "ping") announce(event);
      };
      ws.onclose = (e) => {
        if (ws !== socket) return;
        clearTimeout(quiet);
        // 4001: signed in for too long on one ticket. 1008, or no greeting: not accepted.
        again(e.code === 1008 || (!greeted && attempt >= 3), e.code === 4001);
      };
    }
    const wake = () => { if (!socket || socket.readyState === WebSocket.CLOSED) { attempt = 0; again(false, true); } };
    timer = setTimeout(connect, 0);
    window.addEventListener("online", wake);
    return () => {
      stopped = true;
      clearTimeout(timer);
      clearTimeout(quiet);
      window.removeEventListener("online", wake);
      const ws = socket;
      socket = null;
      ws?.close();
    };
  }, [on]);

  const people = useLoad(on ? `officers:${me.staffNo}` : null, (signal) => alerts.assignees(signal));
  const checks = useLoad(on ? "health" : null, (signal) => live.health(signal));
  const { reload: checkHealth } = checks;
  const version = useLoad(`version:${epoch}`, (signal) => live.version(signal));
  const { reload: checkVersion } = version;
  useEffect(() => {
    const timer = setInterval(() => { checkHealth(); checkVersion(); }, 30_000);
    return () => clearInterval(timer);
  }, [checkHealth, checkVersion]);

  // Browsers allow sound only after a click or a key.
  useEffect(() => {
    if (!sound) return;
    window.addEventListener("pointerdown", unlockSound, { once: true });
    window.addEventListener("keydown", unlockSound, { once: true });
    return () => { window.removeEventListener("pointerdown", unlockSound); window.removeEventListener("keydown", unlockSound); };
  }, [sound]);

  const subscribe = useCallback((fn: (e: LiveEvent) => void) => {
    subscribers.add(fn);
    return () => { subscribers.delete(fn); };
  }, [subscribers]);

  const officers = useMemo(() => people.data?.officers ?? [], [people.data]);
  const value = useMemo<Live>(() => ({
    connection, epoch, subscribe, notices, sound, officers,
    hideNotice: (id) => setNotices((n) => n.filter((x) => x.alertId !== id)),
    setSound: (on) => {
      setSoundState(on);
      localStorage.setItem(SOUND_KEY, on ? "on" : "off");
      if (on) chime(false);
    },
    health: checks.error ? null : checks.data, healthError: checks.error,
    outdated: versionProblem(version.data, version.error?.status, lang),
    nameOf: (id) => officers.find((o) => o.officerId === id)?.name ?? t("Officer {id}", { id: id.slice(0, 8) }),
  }), [connection, epoch, subscribe, notices, sound, officers, checks.data, checks.error, version.data, version.error, lang, t]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useLive(): Live {
  const value = useContext(Context);
  if (!value) throw new Error("useLive needs LiveProvider");
  return value;
}
/** Calls `handler` for each event while the component is on screen. */
export function useLiveEvent(handler: (e: LiveEvent) => void) {
  const { subscribe } = useLive();
  const run = useEffectEvent(handler);
  useEffect(() => subscribe((e) => run(e)), [subscribe]);
}
/** Reads again after each connection, as events may have been missed before it. */
export function useRefreshOnReconnect(reload: () => void) {
  const { epoch } = useLive();
  const run = useEffectEvent(reload);
  const first = useRef(epoch);
  useEffect(() => { if (epoch !== first.current) run(); }, [epoch]);
}
