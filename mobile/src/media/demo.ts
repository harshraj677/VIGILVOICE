// DEMO DATA. Opens no microphone and joins nothing.
import type { Media, MediaEvents } from "./types";

export class DemoMedia implements Media {
  private timer: ReturnType<typeof setTimeout> | undefined;
  speaker = null;
  async askForMic() { return "granted" as const; }
  async open(_url: string, _token: string, on: MediaEvents) {
    this.timer = setTimeout(() => on.otherSide(true), 2000);
  }
  async mute() {}
  async close() { clearTimeout(this.timer); }
}
