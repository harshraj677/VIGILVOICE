"use client";
import { useSearchParams } from "next/navigation";
import { PageHeader, TextLink } from "@/components/bits";
import { CallSearch } from "@/components/call-search";
import { CallView } from "@/components/call-view";
import { StoredCalls } from "@/components/open-call";
import { useWords } from "@/lib/language";

export default function Transcripts() {
  const { t } = useWords();
  const id = useSearchParams().get("id");
  return (
    <>
      <title>{`${t("Transcripts")} · VIGILVOICE`}</title>
      <PageHeader title={id ? t("Call") : t("Transcripts")} actions={id && <TextLink href="/transcripts">{t("All calls")}</TextLink>}>
        {id ? undefined : t("Open a call to read it, search its words and see which lines the AI flagged.")}
      </PageHeader>
      <div className="space-y-4">
        {id ? <CallView key={id} callId={id} />
          : <><CallSearch /><StoredCalls page="/transcripts" /></>}
      </div>
    </>
  );
}
