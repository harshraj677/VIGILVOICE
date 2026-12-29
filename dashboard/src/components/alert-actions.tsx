"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Ask, type Field } from "@/components/ask";
import { Busy, ErrorNote } from "@/components/bits";
import { NewIncident } from "@/components/new-incident";
import { Button } from "@/components/ui/button";
import { alerts } from "@/lib/api/endpoints";
import type { Alert } from "@/lib/api/types";
import { categoryLabel } from "@/lib/format";
import { useLive } from "@/lib/live";
import { alertRules, type Rule } from "@/lib/rules";
import { useOfficer } from "@/lib/session";
import { useAction } from "@/lib/use-load";

type Open = "assign" | "note" | "escalate" | "resolve" | "dismiss" | "incident" | null;
type Known = Pick<Alert, "alertId" | "status" | "assignedTo" | "category" | "detectionId" | "closure">;
const reason: Field = { name: "reason", label: "Reason", kind: "area", hint: "Kept in the alert's history. Describe the passage, not the person." };

/** What this officer can do with an alert: its `steps`, or the `decision` that closes it. The backend decides. */
export function AlertActions({ alert: a, part, evidenceRead, changed }: {
  alert: Known; part: "steps" | "decision"; /** This officer has opened the newest evidence. */ evidenceRead: boolean; changed: () => void;
}) {
  const me = useOfficer();
  const { officers } = useLive();
  const router = useRouter();
  const [open, setOpen] = useState<Open>(null);
  const act = useAction();
  const id = a.alertId;
  const rules = alertRules(a, me);
  const change = (action: () => Promise<Alert>) => async () => {
    try {
      await action();
    } finally {
      changed(); // after a refusal too: someone else may have taken it
    }
  };
  const now = (action: () => Promise<Alert>) => () => void act.run(change(action));
  const decideBlocked = rules.decide.blocked ?? (a.detectionId && !evidenceRead ? "Open the evidence before deciding." : null);

  const dialogs = {
    assign: (
      <Ask title="Assign this alert" submit="Assign" onClose={() => setOpen(null)}
        description={me.role === "supervisor" ? "Give it to an officer of this prison. An escalated alert goes to a supervisor." : "Take an alert that nobody has. A supervisor can give it to someone else."}
        fields={[{ name: "officer", label: "Officer", kind: "select", options: officers.map((o) => [o.officerId, `${o.name} (${o.role})`] as const) }, { name: "note", label: "Note", kind: "area", optional: true }]}
        onSubmit={(v) => change(() => alerts.assign(id, v.officer!, v.note))()} />
    ),
    note: <Ask title="Add a remark" submit="Add remark" onClose={() => setOpen(null)} description="Remarks stay in the history and cannot be changed later." fields={[{ name: "note", label: "Remark", kind: "area" }]} onSubmit={(v) => change(() => alerts.note(id, v.note!))()} />,
    escalate: <Ask title="Escalate to a supervisor" submit="Escalate" onClose={() => setOpen(null)} description="A supervisor then decides. Nothing else happens by itself." fields={[reason]} onSubmit={(v) => change(() => alerts.escalate(id, v.reason!))()} />,
    resolve: (
      <Ask title="Record your decision" submit="Resolve alert" onClose={() => setOpen(null)} description="You judge this passage only. It is not a finding of guilt, and no action against anyone follows from it."
        fields={[{ name: "assessment", label: "What did you find?", kind: "select", options: [["confirmed", "The passage does need attention"], ["unclear", "I cannot tell from this evidence"]] }, reason]}
        onSubmit={(v) => change(() => alerts.resolve(id, v.assessment as "confirmed" | "unclear", v.reason!))()} />
    ),
    dismiss: <Ask title="Mark as a false alarm" submit="Mark false alarm" onClose={() => setOpen(null)} description="The passage does not need attention. The alert closes and stays in the records, and the same words are not raised again." fields={[reason]} onSubmit={(v) => change(() => alerts.dismiss(id, v.reason!))()} />,
    incident: <NewIncident alertIds={[id]} suggested={categoryLabel(a.category)} onClose={() => setOpen(null)} onCreated={(i) => router.push(`/incidents?id=${i}`)} />,
  };
  const button = (rule: Rule, label: string, onClick: () => void, variant: "default" | "outline" = "outline") => rule.show && (
    <Button variant={variant} disabled={Boolean(rule.blocked) || act.busy} title={rule.blocked ?? undefined} onClick={onClick}>{label}</Button>
  );

  if (part === "decision") {
    return rules.decide.show && (
      <div>
        {open && dialogs[open]}
        <div className="flex flex-wrap gap-2">
          <Button disabled={Boolean(decideBlocked)} onClick={() => setOpen("resolve")}>Resolve</Button>
          <Button variant="outline" disabled={Boolean(decideBlocked)} onClick={() => setOpen("dismiss")}>Mark as false alarm</Button>
        </div>
        <p className="mt-2 text-sm text-muted-foreground">{decideBlocked ?? "You judge the passage, not the person. Your name and reason are kept."}</p>
      </div>
    );
  }
  const blocked = [rules.acknowledge, rules.startReview, rules.escalate, rules.note, rules.assign].find((r) => r.show && r.blocked)?.blocked;
  return (
    <div>
      {open && dialogs[open]}
      <div className="flex flex-wrap items-center gap-2">
        {act.busy && <Busy />}
        {button(rules.acknowledge, "Acknowledge and take it", now(() => alerts.acknowledge(id)), "default")}
        {button(rules.startReview, "Start review", now(() => alerts.startReview(id)), "default")}
        {button(rules.assign, "Assign", () => setOpen("assign"))}
        {button(rules.escalate, "Escalate", () => setOpen("escalate"))}
        {button(rules.note, "Add remark", () => setOpen("note"))}
        {button(rules.incident, "Open an incident", () => setOpen("incident"))}
        {a.closure && <p className="text-sm text-muted-foreground">This alert is closed.</p>}
      </div>
      {blocked && <p className="mt-2 text-sm text-muted-foreground">{blocked}</p>}
      {act.error && <ErrorNote className="mt-3" error={act.error} />}
    </div>
  );
}
