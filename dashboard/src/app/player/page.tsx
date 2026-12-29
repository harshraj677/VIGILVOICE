"use client";
import { useSearchParams } from "next/navigation";
import { AudioPlayer, usePlayback } from "@/components/audio-player";
import { PageHeader, Panel, TextLink } from "@/components/bits";
import { StoredCalls } from "@/components/open-call";
import { TranscriptView } from "@/components/transcript";

export default function PlayerPage() {
  const id = useSearchParams().get("id");
  const playback = usePlayback(id);
  return (
    <>
      <title>Audio player · VIGILVOICE</title>
      <PageHeader title="Audio player" actions={id && <TextLink href="/player">Choose another recording</TextLink>}>
        {id ? "Select a time in the transcript to hear it from there. Each playback is recorded in the audit log." : "Choose a recording to listen to it beside its transcript."}
      </PageHeader>
      {id ? <div className="space-y-4"><Panel className="z-10 lg:sticky lg:top-16"><AudioPlayer key={id} callId={id} playback={playback} /></Panel><TranscriptView key={`t${id}`} callId={id} onTime={playback.playFrom} /></div>
        : <StoredCalls page="/player" />}
    </>
  );
}
