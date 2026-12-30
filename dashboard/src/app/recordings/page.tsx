"use client";
import { Upload as UploadIcon } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Busy, ErrorNote, PageHeader, Panel, TextLink } from "@/components/bits";
import { CallView } from "@/components/call-view";
import { StoredCalls } from "@/components/open-call";
import { PENDING } from "@/components/transcript";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError } from "@/lib/api/client";
import { recordings } from "@/lib/api/endpoints";
import { useUploads } from "@/lib/calls";
import { useOfficer } from "@/lib/session";
import { useAction, useLoad } from "@/lib/use-load";
import { useWords } from "@/lib/language";

export default function Recordings() {
  const { t } = useWords();
  const id = useSearchParams().get("id");
  return (
    <>
      <title>{`${t("Recorded audio")} · VIGILVOICE`}</title>
      <PageHeader title={id ? t("Recording") : t("Recorded audio")} actions={id && <TextLink href="/recordings">{t("Upload another")}</TextLink>}>
        {id ? undefined : t("Send an authorised recording for transcription and screening. An officer reviews whatever is found.")}
      </PageHeader>
      {id ? <Recording key={id} id={id} /> : <div className="grid items-start gap-4 xl:grid-cols-[26rem_minmax(0,1fr)]"><UploadForm /><StoredCalls page="/recordings" /></div>}
    </>
  );
}

function Recording({ id }: { id: string }) {
  const { t } = useWords();
  const me = useOfficer();
  const status = useLoad(`recording:${id}`, (signal) => recordings.status(id, signal));
  const { busy, error, run } = useAction();
  const [round, setRound] = useState(0);
  // The transcript below checks for itself; this is for the panel that offers another try.
  const state = status.data?.callStatus;
  const { reload } = status;
  useEffect(() => {
    if (!state || !PENDING.includes(state)) return;
    const timer = setInterval(reload, 4_000);
    return () => clearInterval(timer);
  }, [state, reload]);
  return (
    <div className="space-y-4">
      {status.data?.callStatus === "failed" && (
        <Panel title={t("Transcription failed")}>
          <Button disabled={busy || (me.role !== null && me.role !== "supervisor")} onClick={async () => { if (await run(() => recordings.reprocess(id))) { status.reload(); setRound((n) => n + 1); } }}>{busy && <Busy />}{t("Transcribe again")}</Button>
          <p className="mt-2 text-sm text-muted-foreground">{t("For supervisors. Damaged or unreadable files must be uploaded again.")}</p>
          {error && <ErrorNote className="mt-3" error={error.missingRoute ? new ApiError(404, "The running backend cannot transcribe a recording again yet.") : error} />}
        </Panel>
      )}
      <CallView key={round} callId={id} />
    </div>
  );
}

function UploadForm() {
  const { t } = useWords();
  const router = useRouter();
  const { add } = useUploads();
  const [file, setFile] = useState<File | null>(null);
  const [key, setKey] = useState("");
  const [authority, setAuthority] = useState("");
  const [recordedAt, setRecordedAt] = useState("");
  const [notLegal, setNotLegal] = useState(false);
  const [separate, setSeparate] = useState(false);
  const [share, setShare] = useState(0);
  const { busy, error, run } = useAction();
  const twin = typeof error?.body.existingCallId === "string" ? error.body.existingCallId : null;
  // The same key makes a repeat safe, so it must change whenever what is sent changes.
  const changed = <T,>(set: (v: T) => void) => (v: T) => { set(v); setKey(crypto.randomUUID()); };
  const ready = file && authority.trim() && notLegal;
  return (
    <Panel title={t("Upload a recording")}>
      <form className="space-y-4" onSubmit={(e) => {
        e.preventDefault();
        if (!ready || busy) return;
        void run(async () => {
          const form = new FormData();
          form.set("authorityRef", authority.trim());
          form.set("notLegalCall", "true");
          if (recordedAt) form.set("recordedAt", `${recordedAt}:00+05:30`);
          if (separate) form.set("confirmSeparate", "true");
          form.set("file", file);
          setShare(0);
          const made = await recordings.upload(form, key, setShare);
          add({ callId: made.callId, name: file.name, at: new Date().toISOString() });
          router.push(`/recordings?id=${made.callId}`);
        });
      }}>
        <div>
          <Label htmlFor="file" className="mb-1.5">{t("Audio file")}</Label>
          {/* The browser writes its own button in its own language: this one lies over it, and a file can still be dropped on it. */}
          <span className="relative flex items-center gap-3 rounded-md border border-input bg-card px-3 py-2 text-sm shadow-xs has-focus-visible:border-ring has-focus-visible:ring-3 has-focus-visible:ring-ring/50">
            <span aria-hidden="true" className="shrink-0 rounded bg-secondary px-2 py-1 font-medium text-secondary-foreground">{t("Choose file")}</span>
            <span className={file ? "min-w-0 break-all" : "text-muted-foreground"}>{file ? file.name : t("No file chosen")}</span>
            <input id="file" type="file" accept=".wav,.mp3,.m4a,.ogg,audio/*" className="absolute inset-0 w-full cursor-pointer opacity-0" onChange={(e) => { changed(setFile)(e.target.files?.[0] ?? null); setSeparate(false); }} />
          </span>
          <p className="mt-1 text-sm text-muted-foreground">{t("WAV, MP3, M4A or OGG. For now use acted or synthetic recordings only.")}</p>
        </div>
        <div>
          <Label htmlFor="authority" className="mb-1.5">{t("Authority for reviewing this call")}</Label>
          <Input id="authority" className="bg-card" maxLength={200} value={authority} onChange={(e) => changed(setAuthority)(e.target.value)} />
          <p className="mt-1 text-sm text-muted-foreground">{t("The order or approval number that allows it.")}</p>
        </div>
        <div>
          <Label htmlFor="recorded" className="mb-1.5">{t("Recorded on")} <span className="font-normal text-muted-foreground">{t("(optional, India time)")}</span></Label>
          <Input id="recorded" type="datetime-local" className="bg-card" value={recordedAt} onChange={(e) => changed(setRecordedAt)(e.target.value)} />
        </div>
        <Label className="items-start leading-snug font-normal"><Checkbox className="mt-0.5" checked={notLegal} onCheckedChange={(v) => setNotLegal(v === true)} />{t("I confirm this is not a call with a lawyer or another privileged contact.")}</Label>
        {twin && <Label className="items-start leading-snug font-normal"><Checkbox className="mt-0.5" checked={separate} onCheckedChange={(v) => changed(setSeparate)(v === true)} />{t("This is a separate call with the same audio. Store it anyway.")}</Label>}
        {busy && <div role="status"><progress className="h-2 w-full accent-(--primary)" value={share} max={1} /><p className="text-sm text-muted-foreground">{share < 1 ? t("Sending, {n}%", { n: Math.round(share * 100) }) : t("Checking and storing the file…")}</p></div>}
        {error && <ErrorNote error={error} />}
        {twin && <TextLink href={`/recordings?id=${twin}`}>{t("Open the recording that is already stored")}</TextLink>}
        <Button type="submit" variant="brand" className="w-full" disabled={!ready || busy}>{busy ? <Busy /> : <UploadIcon />}{t("Upload and analyse")}</Button>
      </form>
    </Panel>
  );
}
