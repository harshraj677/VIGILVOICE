"use client";
import { TextLink } from "@/components/bits";
import type { Act } from "@/lib/api/types";
import { ACTIONS, incidentStatusLabel, shortId, statusLabel, when, words } from "@/lib/format";
import { T, useWords } from "@/lib/language";

export const actLabel = (a: Pick<Act, "action" | "about">) => a.action === "created" && a.about === "incident" ? "Incident opened" : ACTIONS[a.action] ?? words(a.action);
/** Who did what to which alert or incident. `plain` leaves out links the role cannot follow. */
export function ActivityList({ acts, plain }: { acts: Act[]; plain?: boolean }) {
  const { lang, t, l } = useWords();
  return (
    <ul className="divide-y">{acts.map((a) => {
      const label = a.about === "alert" ? statusLabel : incidentStatusLabel;
      const number = <span className="font-mono text-sm">{shortId(a.aboutId)}</span>;
      return (
        <li key={a.id} className="px-4 py-2.5">
          <p><T p={a.about === "alert" ? "{action} by {name}, alert {number}" : "{action} by {name}, incident {number}"} v={{ action: <span className="font-medium">{l(actLabel(a))}</span>, name: a.officerName, number: plain ? number : <TextLink href={`/${a.about}s?id=${a.aboutId}`}>{number}</TextLink> }} />
            {a.fromStatus && a.toStatus && a.fromStatus !== a.toStatus && <span className="text-muted-foreground"> ({t("{from} to {to}|state", { from: l(label(a.fromStatus)).toLowerCase(), to: l(label(a.toStatus)).toLowerCase() })})</span>}</p>
          {a.note ? <p className="max-w-[65ch] text-sm break-words whitespace-pre-wrap">{a.note}</p> : plain && a.hasNote && <p className="text-sm text-muted-foreground">{t("Has a remark. Your role does not show its words.")}</p>}
          <time dateTime={a.at} className="text-xs text-muted-foreground">{when(a.at, lang)}</time>
        </li>);
    })}</ul>
  );
}
