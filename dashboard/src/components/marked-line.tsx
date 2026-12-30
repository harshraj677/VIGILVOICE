import type { Severity } from "@/lib/api/types";
import { categoryShort, position, severityLabel } from "@/lib/format";
import { pieces, worst, type Mark } from "@/lib/marks";
import { useWords } from "@/lib/language";
import { cn } from "@/lib/utils";

const INK: Record<Severity, string> = {
  critical: "bg-risk-critical/15 decoration-risk-critical", high: "bg-risk-high/20 decoration-risk-high",
  medium: "bg-risk-medium/25 decoration-risk-medium", low: "bg-risk-low/20 decoration-risk-low", info: "bg-muted decoration-muted-foreground",
};
/** A line of the transcript with the AI's exact quotes marked. A quote plays from its own words. */
export function MarkedLine({ text, marks = [], find = "", onPlay }: { text: string; marks?: Mark[]; find?: string; onPlay?: (ms: number, findingId: string, endMs?: number) => void }) {
  const { l, t } = useWords();
  return (
    <>
      {pieces(text, marks, find).map((p, i) => {
        const inner = p.found ? <mark className="rounded-xs bg-gold/50 text-inherit">{p.text}</mark> : p.text;
        const mark = worst(p.marks);
        if (!mark) return <span key={i}>{inner}</span>;
        const about = `${l(severityLabel(mark.severity))}: ${[...new Set(p.marks.map((m) => l(categoryShort(m.category))))].join(", ")}, ${t("at {time}", { time: position(mark.ms) })}`;
        const style = cn("rounded-xs px-0.5 font-medium underline decoration-2 underline-offset-4 box-decoration-clone", INK[mark.severity]);
        return onPlay
          // Not a <button>: browsers lay one out as a block, which breaks a sentence that wraps.
          ? <span key={i} role="button" tabIndex={0} title={`${about}. ${t("Select to hear it.")}`} className={cn(style, "cursor-pointer hover:brightness-95")} onClick={() => onPlay(mark.ms, mark.findingId, mark.endMs)}
              onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPlay(mark.ms, mark.findingId, mark.endMs); } }}>{inner}<span className="sr-only"> ({t("AI finding")}, {about}. {t("Play")})</span></span>
          : <mark key={i} title={about} className={cn(style, "text-inherit")}>{inner}<span className="sr-only"> ({t("AI finding")}, {about})</span></mark>;
      })}
    </>
  );
}
