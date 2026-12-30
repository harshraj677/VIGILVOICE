"use client";
import { CircleCheck, CircleHelp, CircleX, TriangleAlert } from "lucide-react";
import { useEffect } from "react";
import { ErrorNote, Loading, Panel } from "@/components/bits";
import { dashboard } from "@/lib/api/endpoints";
import type { Service } from "@/lib/api/types";
import { timeOfDay, when } from "@/lib/format";
import { Said, useWords } from "@/lib/language";
import { useLive } from "@/lib/live";
import { useLoad } from "@/lib/use-load";

const LOOK = {
  running: ["Running", "text-good", CircleCheck], degraded: ["Degraded", "text-gold-ink", TriangleAlert],
  offline: ["Offline", "text-high", CircleX], unknown: ["Unknown", "text-muted-foreground", CircleHelp],
} as const;

export function ServiceHealth() {
  const { lang, t, l } = useWords();
  const { connection } = useLive();
  const health = useLoad("services", (signal) => dashboard.health(signal));
  const { reload } = health;
  useEffect(() => { const t = setInterval(reload, 15_000); return () => clearInterval(t); }, [reload]);
  const socket: Service = { name: "Live updates (WebSocket)", lastActivityAt: null, ...({
    online: { state: "running", detail: "This screen is connected." }, connecting: { state: "unknown", detail: "Connecting." },
    reconnecting: { state: "offline", detail: "This screen lost the connection and is trying again." },
    refused: { state: "offline", detail: "The service refused this screen's connection." },
    off: { state: "unknown", detail: "Not used by your role." },
  } as const)[connection] };
  return (
    <Panel title={t("System health")} note={health.data && !health.error ? t("Checked at {time} IST, and again every 15 seconds.", { time: timeOfDay(health.data.checkedAt) }) : undefined} flush>
      {/* An old answer must not keep saying "running" once the service stops answering. */}
      {health.error ? <div className="p-4"><ErrorNote error={health.error} retry={reload} /><p className="mt-2 text-sm text-muted-foreground">{t("Until it answers, the state of every service is unknown.")}</p></div> : !health.data ? <Loading /> : (
        <ul className="divide-y">{[...health.data.services, socket].map((s) => {
          const [label, tone, Icon] = LOOK[s.state];
          return (
            <li key={s.name} className="grid gap-x-4 px-4 py-2.5 sm:grid-cols-[13rem_7rem_minmax(0,1fr)]">
              <span className="font-medium">{l(s.name)}</span>
              <span className={`flex items-center gap-1.5 font-semibold ${tone}`}><Icon className="size-4" aria-hidden />{t(label)}</span>
              <span className="text-sm text-muted-foreground"><Said>{s.detail}</Said>{s.lastActivityAt && s.state !== "running" && ` ${t("Last activity: {time}.", { time: when(s.lastActivityAt, lang) })}`}</span>
            </li>);
        })}</ul>
      )}
    </Panel>
  );
}
