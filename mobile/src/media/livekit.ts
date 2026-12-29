// Joins the room that the backend made. The app cannot make one.
import { ConnectionQuality, Room, RoomEvent, Track, TrackEvent } from "livekit-client";
import * as platform from "./platform";
import type { Media, MediaEvents, Quality } from "./types";

const AUDIO = { echoCancellation: true, noiseSuppression: true, autoGainControl: true };
const QUALITY: Partial<Record<ConnectionQuality, Quality>> = {
  [ConnectionQuality.Excellent]: "good", [ConnectionQuality.Good]: "good",
  [ConnectionQuality.Poor]: "poor", [ConnectionQuality.Lost]: "lost",
};

export class LiveKitMedia implements Media {
  private room: Room | null = null;
  private micLost: () => void = () => {};
  private queue: Promise<void> = Promise.resolve();
  speaker = platform.speaker;
  askForMic = platform.askForMic;

  async open(url: string, token: string, on: MediaEvents) {
    await this.close();
    // Muting stops the microphone itself, not only the sending.
    const room = new Room({ audioCaptureDefaults: AUDIO, publishDefaults: { stopMicTrackOnMute: true }, disconnectOnPageLeave: true });
    this.room = room;
    const here = () => { if (this.room === room) on.otherSide(room.remoteParticipants.size > 0); };
    const mine = (f: () => void) => () => { if (this.room === room) f(); };
    room
      .on(RoomEvent.ParticipantConnected, here)
      .on(RoomEvent.ParticipantDisconnected, here)
      .on(RoomEvent.Reconnecting, mine(on.reconnecting))
      .on(RoomEvent.Reconnected, mine(() => { on.reconnected(); here(); }))
      .on(RoomEvent.Disconnected, mine(() => { this.room = null; void platform.stopAudio(); on.closed(); }))
      .on(RoomEvent.ConnectionQualityChanged, (q, who) => { if (who.isLocal) on.quality(QUALITY[q] ?? "unknown"); })
      .on(RoomEvent.TrackSubscribed, (t) => { if (t.kind === Track.Kind.Audio) platform.play(t); })
      .on(RoomEvent.TrackUnsubscribed, (t) => platform.stopPlaying(t));
    try {
      await platform.startAudio();
      await room.connect(url, token);
      if (this.room !== room) throw new Error("closed");
      this.micLost = mine(on.micLost);
      here();
    } catch (e) {
      if (this.room === room) await this.close();
      else await room.disconnect();
      throw e;
    }
  }
  /** One at a time and in order: a "mute" must not overtake a microphone that is still starting. */
  mute(on: boolean): Promise<void> {
    const next = this.queue.then(() => this.setMic(!on));
    this.queue = next.catch(() => {});
    return next;
  }
  private async setMic(on: boolean) {
    const room = this.room;
    if (!room) return;
    const first = room.localParticipant.audioTrackPublications.size === 0;
    if (first && !on) return;
    const sent = await room.localParticipant.setMicrophoneEnabled(on, AUDIO);
    if (this.room !== room) sent?.track?.stop(); // the call ended while it was starting
    else if (first) sent?.track?.on(TrackEvent.Ended, this.micLost);
  }
  async close() {
    const room = this.room;
    this.room = null;
    if (!room) return;
    room.localParticipant.trackPublications.forEach((p) => p.track?.stop()); // at once, whatever the network does
    await room.disconnect().catch(() => {});
    await platform.stopAudio();
  }
}
