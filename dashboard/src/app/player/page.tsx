"use client";
import { useSearchParams } from "next/navigation";
import { PageHeader, TextLink } from "@/components/bits";
import { CallView } from "@/components/call-view";
import { StoredCalls } from "@/components/open-call";

export default function PlayerPage() {
  const id = useSearchParams().get("id");
  return (
    <>
      <title>Audio player · VIGILVOICE</title>
      <PageHeader title="Audio player" actions={id && <TextLink href="/player">Choose another recording</TextLink>}>
        {id ? "Select a time in the transcript to hear it from there. Each playback is recorded in the audit log." : "Choose a recording to listen to it beside its transcript."}
      </PageHeader>
      {id ? <CallView key={id} callId={id} />
        : <StoredCalls page="/player" />}
    </>
  );
}
