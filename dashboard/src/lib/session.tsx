"use client";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { ApiError, setDevOfficer, setSignedOutHandler } from "@/lib/api/client";
import { auth, dashboard } from "@/lib/api/endpoints";
import type { Officer } from "@/lib/api/types";

// password     the backend has /v1/auth and an HttpOnly cookie
// development  it has not: it trusts a staff number sent from this machine
export type SignInMode = "password" | "development";
type State =
  | { phase: "checking" }
  | { phase: "unreachable"; message: string }
  | { phase: "signed_out"; mode: SignInMode; message?: string }
  | { phase: "signed_in"; mode: SignInMode; officer: Officer };

interface Session {
  state: State;
  signIn: (staffNo: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  retry: () => void;
}
const Context = createContext<Session | null>(null);
const DEV_KEY = "vigilvoice.dev-officer";
const IDLE_KEY = "vigilvoice.idle-minutes";

/** Development sign-in only: the backend looks up the staff number and trusts it. */
async function lookUp(staffNo: string): Promise<Officer> {
  setDevOfficer(staffNo);
  return dashboard.me();
}

async function discover(): Promise<State> {
  setDevOfficer(null);
  try {
    return { phase: "signed_in", mode: "password", officer: await auth.me() };
  } catch (e) {
    if (!(e instanceof ApiError)) throw e;
    if (e.status === 401) return { phase: "signed_out", mode: "password" };
    if (!e.missingRoute) return { phase: "unreachable", message: e.message };
  }
  const staffNo = sessionStorage.getItem(DEV_KEY);
  if (!staffNo) return { phase: "signed_out", mode: "development" };
  try {
    return { phase: "signed_in", mode: "development", officer: await lookUp(staffNo) };
  } catch (e) {
    setDevOfficer(null);
    const status = e instanceof ApiError ? e.status : 0;
    if (status !== 401 && status !== 403) return { phase: "unreachable", message: (e as Error).message };
    sessionStorage.removeItem(DEV_KEY);
    return { phase: "signed_out", mode: "development" };
  }
}

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<State>({ phase: "checking" });
  const [tick, setTick] = useState(0);

  const drop = useCallback((message?: string) => {
    setDevOfficer(null);
    sessionStorage.removeItem(DEV_KEY);
    setState((s) => (s.phase === "signed_in" ? { phase: "signed_out", mode: s.mode, message } : s));
  }, []);

  useEffect(() => {
    let current = true;
    discover().then((s) => { if (current) setState(s); },
      () => { if (current) setState({ phase: "unreachable", message: "Cannot reach the VIGILVOICE service." }); });
    return () => { current = false; };
  }, [tick]);

  useEffect(() => {
    setSignedOutHandler(() => drop("Your sign-in has ended. Sign in again."));
    return () => setSignedOutHandler(() => {});
  }, [drop]);

  // The dashboard asks for system health in the background, which the backend counts as
  // activity. So the idle limit is applied here too, from what the officer really does.
  const watchIdle = state.phase === "signed_in" && state.mode === "password";
  useEffect(() => {
    if (!watchIdle) return;
    const limit = Number(sessionStorage.getItem(IDLE_KEY) ?? 15) * 60_000;
    let last = Date.now();
    const active = () => { last = Date.now(); };
    const names = ["pointerdown", "pointermove", "keydown", "wheel", "touchstart"] as const;
    names.forEach((n) => window.addEventListener(n, active, { passive: true }));
    const timer = setInterval(async () => {
      if (Date.now() - last < limit) return;
      clearInterval(timer);
      // Going to the sign-in page can cancel a request, which would leave the session open
      // on the server. So wait for the answer, but not long: the screen must still lock.
      await Promise.race([auth.logout().catch(() => {}), new Promise((done) => setTimeout(done, 3_000))]);
      drop("You were signed out because the screen was not used.");
    }, 10_000);
    return () => { clearInterval(timer); names.forEach((n) => window.removeEventListener(n, active)); };
  }, [watchIdle, drop]);

  const mode = "mode" in state ? state.mode : null;
  const value = useMemo<Session>(() => ({
    state,
    async signIn(staffNo, password) {
      if (mode === "password") {
        const answer = await auth.login(staffNo, password);
        sessionStorage.setItem(IDLE_KEY, String(answer.idleMinutes));
        setState({ phase: "signed_in", mode, officer: answer.officer });
        return;
      }
      try {
        const officer = await lookUp(staffNo);
        sessionStorage.setItem(DEV_KEY, staffNo);
        setState({ phase: "signed_in", mode: "development", officer });
      } catch (e) {
        setDevOfficer(null);
        if (e instanceof ApiError && e.status === 401) throw new ApiError(401, "No active officer has this staff number.");
        throw e;
      }
    },
    async signOut() {
      if (mode === "password") await auth.logout();
      drop();
    },
    retry: () => { setState({ phase: "checking" }); setTick((t) => t + 1); },
  }), [state, mode, drop]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useSession(): Session {
  const value = useContext(Context);
  if (!value) throw new Error("useSession needs SessionProvider");
  return value;
}
/** Only inside signed-in screens. */
export function useOfficer(): Officer {
  const { state } = useSession();
  if (state.phase !== "signed_in") throw new Error("Not signed in");
  return state.officer;
}
