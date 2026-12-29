export type Mic = "granted" | "denied";
export type Quality = "good" | "poor" | "lost" | "unknown";
export interface MediaEvents {
  otherSide(here: boolean): void;
  reconnecting(): void;
  reconnected(): void;
  /** The connection is over and will not come back by itself. */
  closed(): void;
  quality(q: Quality): void;
  /** The microphone stopped without being asked to, for example because permission was withdrawn. */
  micLost(): void;
}
export interface Media {
  /** Asks the person. Nothing listens yet. */
  askForMic(): Promise<Mic>;
  /** Joins with the microphone off. */
  open(url: string, token: string, events: MediaEvents): Promise<void>;
  /** false starts the microphone. Only after askForMic() was granted. */
  mute(on: boolean): Promise<void>;
  /** null: this platform cannot choose. */
  speaker: ((on: boolean) => Promise<void>) | null;
  /** Releases the microphone and leaves. Safe to repeat. */
  close(): Promise<void>;
}
