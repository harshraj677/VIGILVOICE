"use client";
import { Ask } from "@/components/ask";
import { useWords } from "@/lib/language";
import { incidents } from "@/lib/api/endpoints";

export function NewIncident({ alertIds, suggested, onClose, onCreated }: { alertIds: string[]; suggested: string; onClose: () => void; onCreated: (id: string) => void }) {
  const { t, tn } = useWords();
  return (
    <Ask title={t("Open an incident")} submit={t("Open incident")} onClose={onClose}
      description={tn(alertIds.length, "Groups this alert for follow-up. You become the assigned officer. Category and severity come from the most severe alert.", "Groups {n} alerts for follow-up. You become the assigned officer. Category and severity come from the most severe alert.")}
      fields={[
        { name: "title", label: t("Title"), initial: suggested, max: 200, hint: t("Leave out names of prisoners and contacts.") },
        { name: "description", label: t("What needs follow-up"), kind: "area", max: 5000 },
      ]}
      onSubmit={async (v) => {
        const made = await incidents.create({ title: v.title!, description: v.description!, alertIds });
        onCreated(made.incidentId);
      }} />
  );
}
