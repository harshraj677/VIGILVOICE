"use client";
import { Angry, Annoyed, CircleHelp, FileText, Frown, HeartPulse, Meh, Play, Smile, Zap } from "lucide-react";
import { Busy, Panel } from "@/components/bits";
import { Title } from "@/components/language-bar";
import { Button } from "@/components/ui/button";
import type { CallReport, Emotion, FindingVoice, VoiceState } from "@/lib/api/types";
import { position, speakerLabel } from "@/lib/format";
import type { Phrase } from "@/lib/i18n";
import { useWords } from "@/lib/language";
import { cn } from "@/lib/utils";
import { STRAINED, voiceLanes, worthHearing } from "@/lib/voice";

const LABEL: Record<Emotion, Phrase> = { anger: "Anger", fear: "Fear", distress: "Distress|voice", sadness: "Sadness", disgust: "Disgust", happiness: "Happiness", surprise: "Surprise", calm: "Calm or neutral" };
const ICON = { anger: Angry, fear: HeartPulse, distress: HeartPulse, sadness: Frown, disgust: Annoyed, happiness: Smile, surprise: Zap, calm: Meh } as const;
const FIT: Record<FindingVoice["fit"], Phrase> = {
  fits: "The voice fits these words. This supports the finding but does not prove it.",
  other_emotion: "Emotion is heard, but not the kind these words suggest. Listen to the passage.",
  calm: "The voice sounds calm or neutral. That does not make the words harmless: planned threats are often said calmly.",
  unclear: "The voice could not be judged here. Listen to the passage.",
};
const STATE: Record<Exclude<VoiceState, "done">, Phrase> = {
  off: "Voice analysis is switched off in the backend.", no_recording: "No recording was kept, so the voices could not be heard.",
  not_started: "The voices are heard once the transcript is finished.", in_progress: "The model is listening to the call. This page updates by itself.",
  failed: "The voices of this call could not be analysed. The findings from the words are not affected.",
};

/** An emotion by its name and an icon. It has no colour of its own: red, orange and yellow are severities. */
export function VoiceTag({ emotion }: { emotion: Emotion }) {
  const { t } = useWords();
  const Icon = ICON[emotion];
  return <span data-emotion={emotion} className={cn("inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-semibold whitespace-nowrap ring-1", STRAINED.includes(emotion) ? "bg-secondary text-primary ring-primary/40" : "bg-muted text-muted-foreground ring-border")}><Icon className="size-3.5" aria-hidden />{t(LABEL[emotion])}</span>;
}

/** Whether the voice and the words of a finding point the same way. */
export function VoiceFit({ voice, className }: { voice: FindingVoice; className?: string }) {
  const { t } = useWords();
  return (
    <div data-voice-fit={voice.fit} className={className}>
      <p className="flex flex-wrap gap-2">{voice.emotions.length ? voice.emotions.map((e) => <VoiceTag key={e} emotion={e} />) : <span className="inline-flex items-center gap-1 text-sm text-muted-foreground"><CircleHelp className="size-4" aria-hidden />{t("Could not be told")}</span>}</p>
      <p className="mt-2 break-words">{t(FIT[voice.fit])}</p>
      <p className="mt-1 text-sm text-muted-foreground">{t("The severity does not depend on the voice.")}</p>
    </div>
  );
}

/** What was heard in the whole call: when each emotion was heard, and strained lines that no finding covers. */
export function VoicePanel({ voice, length, onPlay, onLine }: {
  voice: NonNullable<CallReport["voice"]>; /** In milliseconds. */ length: number; onPlay?: (ms: number, endMs?: number) => void; onLine: (segmentId: string) => void;
}) {
  const { t, l } = useWords();
  const { lanes, untold } = voiceLanes(voice.lines, length);
  const listen = worthHearing(voice.lines);
  return (
    <Panel id="voice" title={<Title p="Emotion in the voice" />} note={t("A model on this computer listened to the sound, not to the words. It is often wrong, most of all on a phone line. Use it to decide what to listen to, never as proof.")}>
      {voice.state !== "done" ? <p role="status" data-voice={voice.state} className="flex items-center gap-2 text-muted-foreground">{t(STATE[voice.state])}{voice.state === "in_progress" && <Busy />}</p> : (
        <div data-voice="done" className="space-y-5">
          {lanes.length === 0 ? <p>{t("No emotion could be told in this call.")}</p> : (
            <div>
              <h3 className="text-sm font-semibold"><Title p="When it was heard" /></h3>
              <ul className="mt-2 space-y-1">
                {lanes.map((lane) => (
                  <li key={lane.emotion} className="grid items-center gap-x-3 sm:grid-cols-[10rem_minmax(0,1fr)_4rem]">
                    <span><VoiceTag emotion={lane.emotion} /></span>
                    <span className="relative block h-6">
                      <span aria-hidden className="absolute inset-x-0 top-1/2 h-px bg-border" />
                      {lane.spots.map((s) => {
                        const said = t("Play from {time}", { time: position(s.ms) });
                        const look = <span className={cn("absolute inset-x-0 top-1/2 h-3 -translate-y-1/2 rounded-sm ring-1 ring-card group-hover:h-4", STRAINED.includes(lane.emotion) ? "bg-primary" : "bg-muted-foreground/50")} />;
                        const place = { left: `min(${s.left}%, calc(100% - 0.5rem))`, width: `${s.width}%` };
                        return onPlay ? <button key={s.id} type="button" title={`${t(LABEL[lane.emotion])}: ${said}`} aria-label={`${t(LABEL[lane.emotion])}: ${said}`} className="group absolute inset-y-0 min-w-2" style={place} onClick={() => onPlay(s.ms, s.endMs)}>{look}</button>
                          : <span key={s.id} className="absolute inset-y-0 min-w-2" style={place}>{look}</span>;
                      })}
                    </span>
                    <span className="text-sm text-muted-foreground tabular-nums sm:text-right">{t("{n}%|of the talk", { n: lane.share })}</span>
                  </li>
                ))}
              </ul>
              {untold > 0 && <p className="mt-2 text-sm text-muted-foreground">{t("In {n}% of the talk no emotion could be told: too short, too quiet or mixed.", { n: untold })}</p>}
            </div>
          )}
          {listen.length > 0 && (
            <div className="border-t pt-4">
              <h3 className="text-sm font-semibold"><Title p="Strained voice, with no finding in the words" /></h3>
              <p className="mt-1 text-sm text-muted-foreground">{t("The words raised nothing here. Listen before you rule anything out.")}</p>
              <ul className="mt-2 divide-y">
                {listen.map((v) => (
                  <li key={v.segment_id} className="flex flex-wrap items-center gap-x-3 gap-y-2 py-2">
                    <span className="text-sm font-semibold tabular-nums">{t("{from} to {to}", { from: position(v.start_time * 1000), to: position(v.end_time * 1000) })}</span>
                    <VoiceTag emotion={v.emotion!} /><span className="text-sm text-muted-foreground">{l(speakerLabel(v.speaker_id))}</span>
                    <span className="ml-auto flex gap-2 print:hidden">
                      {onPlay && <Button size="sm" variant="outline" onClick={() => onPlay(v.start_time * 1000, v.end_time * 1000)}><Play />{t("Listen")}</Button>}
                      <Button size="sm" variant="outline" onClick={() => onLine(v.segment_id)}><FileText />{t("In transcript")}</Button>
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </Panel>
  );
}
