"use client";
import { Ask } from "@/components/ask";
import { incidents } from "@/lib/api/endpoints";

export function NewIncident({ alertIds, suggested, onClose, onCreated }: { alertIds: string[]; suggested: string; onClose: () => void; onCreated: (id: string) => void }) {
  return (
    <Ask title="Open an incident" submit="Open incident" onClose={onClose}
      description={`Groups ${alertIds.length === 1 ? "this alert" : `${alertIds.length} alerts`} for follow-up. You become the assigned officer. Category and severity come from the most severe alert.`}
      fields={[
        { name: "title", label: "Title", initial: suggested, max: 200, hint: "Leave out names of prisoners and contacts." },
        { name: "description", label: "What needs follow-up", kind: "area", max: 5000 },
      ]}
      onSubmit={async (v) => {
        const made = await incidents.create({ title: v.title!, description: v.description!, alertIds });
        onCreated(made.incidentId);
      }} />
  );
}
