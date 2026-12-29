"use client";
import { Check } from "lucide-react";
import { useState } from "react";
import { Busy, ErrorNote } from "@/components/bits";
import { Brand, Stripe } from "@/components/brand";
import { LanguageSelect } from "@/components/language-bar";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Said, useWords } from "@/lib/language";
import { useSession } from "@/lib/session";
import { useAction } from "@/lib/use-load";

export default function Login() {
  const { t } = useWords();
  const { state, signIn } = useSession();
  const { busy, error, run } = useAction();
  const [staffNo, setStaffNo] = useState("");
  const [password, setPassword] = useState("");
  if (state.phase !== "signed_out") return null;
  const dev = state.mode === "development";
  return (
    <main className="flex min-h-dvh flex-col">
      <title>{`${t("Sign in")} · VIGILVOICE`}</title>
      <header className="bg-card shadow-sm"><div className="flex min-h-19 items-center justify-between gap-3 px-4 py-2 sm:px-10"><Brand /><LanguageSelect className="shrink-0" /></div><Stripe /></header>
      <div className="mx-auto grid w-full max-w-6xl flex-1 items-center gap-6 p-6 max-lg:content-center lg:gap-10 lg:grid-cols-[minmax(0,1fr)_26rem] lg:p-10">
        <div className="max-w-lg max-lg:mx-auto max-lg:text-center">
          <h1 className="text-2xl leading-tight font-bold text-balance text-navy lg:text-4xl">{t("Review of authorised prison calls")}</h1>
          <ul className="mt-6 space-y-3 max-lg:hidden text-base text-muted-foreground">
            {([t("The system points to passages worth hearing. Officers listen, judge and record the decision."), t("For authorised officers. What you open and decide is recorded in the audit log.")]).map((x) => <li key={x} className="flex gap-2.5"><Check className="mt-1 size-4 shrink-0 text-good" aria-hidden />{x}</li>)}
          </ul>
        </div>
        <form className="mx-auto w-full max-w-md space-y-4 rounded-xl border-b-4 border-b-bar bg-card p-7 shadow-lg" onSubmit={(e) => { e.preventDefault(); if (staffNo.trim() && !busy) void run(() => signIn(staffNo.trim(), password)).then(() => setPassword("")); }}>
          <h2 className="text-xl font-semibold">{dev ? t("Development sign-in") : t("Officer sign-in")}</h2>
          {dev && <p className="rounded-md border border-gold/60 bg-gold-soft p-3 text-sm text-gold-ink">{t("This backend has no password check. It trusts the staff number typed here and works only on this computer. It is not authentication and must not be used with real calls.")}</p>}
          {state.message && !error && <p role="status" className="rounded-md bg-secondary p-3 text-sm"><Said>{state.message}</Said></p>}
          <div><Label htmlFor="staff" className="mb-1.5">{t("Staff number")}</Label>
            <Input id="staff" className="h-11 bg-card" autoFocus autoComplete="username" required maxLength={64} value={staffNo} onChange={(e) => setStaffNo(e.target.value)} /></div>
          {!dev && <div><Label htmlFor="password" className="mb-1.5">{t("Password")}</Label>
            <Input id="password" type="password" className="h-11 bg-card" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></div>}
          {error && <ErrorNote error={error} />}
          <Button type="submit" variant="brand" size="lg" className="w-full" disabled={busy}>{busy && <Busy />}{dev ? t("Continue without a password") : t("Sign in")}</Button>
          {!dev && <p className="text-sm text-muted-foreground">{t("Forgotten password? An operator resets it on the server.")}</p>}
        </form>
      </div>
    </main>
  );
}
