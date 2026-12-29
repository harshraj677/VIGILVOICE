"use client";
import { useSearchParams } from "next/navigation";
import { AudioPlayer, usePlayback } from "@/components/audio-player";
import { PageHeader, Panel, TextLink } from "@/components/bits";
import { CallSearch } from "@/components/call-search";
import { StoredCalls } from "@/components/open-call";
import { TranscriptView } from "@/components/transcript";

export default function Transcripts() {
  const id = useSearchParams().get("id");
  const playback = usePlayback(id);
  return (
    <>
      <title>Transcripts · VIGILVOICE</title>
      <PageHeader title={id ? "Transcript" : "Transcripts"} actions={id && <TextLink href="/transcripts">All calls</TextLink>}>
        {id ? undefined : "Open a call to read it, search its words and see which lines the AI flagged."}
      </PageHeader>
      <div className="space-y-4">
        {id ? <><Panel title="Audio"><AudioPlayer callId={id} playback={playback} /></Panel><TranscriptView key={id} callId={id} onTime={playback.playFrom} /></>
          : <><CallSearch /><StoredCalls page="/transcripts" /></>}
      </div>
    </>
  );
}
