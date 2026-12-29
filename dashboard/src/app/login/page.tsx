"use client";
import { useState } from "react";
import { Busy, ErrorNote } from "@/components/bits";
import { Emblem } from "@/components/emblem";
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
    <main className="grid min-h-dvh lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
      <title>{`${t("Sign in")} · VIGILVOICE`}</title>
      <div className="flex flex-col justify-between gap-8 border-b-4 border-gold bg-navy p-8 text-navy-text lg:border-r-4 lg:border-b-0 lg:p-14">
        <div className="flex items-center gap-3"><Emblem className="h-12" /><span className="text-2xl font-semibold tracking-wide text-white">VIGILVOICE</span></div>
        <div className="max-w-md">
          <h1 className="text-3xl font-semibold text-balance text-white lg:text-4xl">{t("Review of authorised prison calls")}</h1>
          <p className="mt-4 text-lg max-lg:hidden">{t("The system points to passages worth hearing. Officers listen, judge and record the decision.")}</p>
        </div>
        <p className="text-sm max-lg:hidden">{t("For authorised officers. What you open and decide is recorded in the audit log.")}</p>
      </div>
      <div className="relative grid place-items-center p-6 pt-18 lg:p-14">
        <LanguageSelect className="absolute! top-5 right-5" />
        <form className="w-full max-w-sm space-y-4" onSubmit={(e) => { e.preventDefault(); if (staffNo.trim() && !busy) void run(() => signIn(staffNo.trim(), password)).then(() => setPassword("")); }}>
          <h2 className="text-xl font-semibold">{dev ? t("Development sign-in") : t("Officer sign-in")}</h2>
          {dev && <p className="rounded-md border border-gold/60 bg-gold-soft p-3 text-sm text-gold-ink">{t("This backend has no password check. It trusts the staff number typed here and works only on this computer. It is not authentication and must not be used with real calls.")}</p>}
          {state.message && !error && <p role="status" className="rounded-md bg-secondary p-3 text-sm"><Said>{state.message}</Said></p>}
          <div><Label htmlFor="staff" className="mb-1.5">{t("Staff number")}</Label>
            <Input id="staff" className="h-11 bg-card" autoFocus autoComplete="username" required maxLength={64} value={staffNo} onChange={(e) => setStaffNo(e.target.value)} /></div>
          {!dev && <div><Label htmlFor="password" className="mb-1.5">{t("Password")}</Label>
            <Input id="password" type="password" className="h-11 bg-card" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></div>}
          {error && <ErrorNote error={error} />}
          <Button type="submit" size="lg" className="w-full" disabled={busy}>{busy && <Busy />}{dev ? t("Continue without a password") : t("Sign in")}</Button>
          {!dev && <p className="text-sm text-muted-foreground">{t("Forgotten password? An operator resets it on the server.")}</p>}
        </form>
      </div>
    </main>
  );
}
