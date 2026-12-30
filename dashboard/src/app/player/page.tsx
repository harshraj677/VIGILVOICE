"use client";
import { useSearchParams } from "next/navigation";
import { PageHeader, TextLink } from "@/components/bits";
import { CallView } from "@/components/call-view";
import { StoredCalls } from "@/components/open-call";
import { useWords } from "@/lib/language";

export default function PlayerPage() {
  const { t } = useWords();
  const id = useSearchParams().get("id");
  return (
    <>
      <title>{`${t("Audio player")} · VIGILVOICE`}</title>
      <PageHeader title={t("Audio player")} actions={id && <TextLink href="/player">{t("Choose another recording")}</TextLink>}>
        {id ? t("Select a time in the transcript to hear it from there. Each playback is recorded in the audit log.") : t("Choose a recording to listen to it beside its transcript.")}
      </PageHeader>
      {id ? <CallView key={id} callId={id} />
        : <StoredCalls page="/player" />}
    </>
  );
}
