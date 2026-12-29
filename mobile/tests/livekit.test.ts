import { LiveKitMedia } from "@/media/livekit";

const log: string[] = [];
let finish: (() => void)[] = [];
jest.mock("@/media/platform", () => ({ askForMic: jest.fn(), speaker: null, startAudio: async () => {}, stopAudio: async () => {}, play: () => {}, stopPlaying: () => {} }));
jest.mock("livekit-client", () => {
  class Room {
    remoteParticipants = new Map();
    localParticipant = {
      audioTrackPublications: new Map(), trackPublications: new Map(),
      setMicrophoneEnabled: async (on: boolean) => {
        mockLog(`start ${on}`);
        await new Promise<void>((ok) => mockFinish(ok));
        const pub = { track: { on: () => {}, stop: () => mockLog("stopped") } };
        this.localParticipant.audioTrackPublications.set("a", pub);
        mockLog(`done ${on}`);
        return pub;
      },
    };
    on() { return this; }
    async connect() {}
    async disconnect() {}
  }
  const names = new Proxy({}, { get: (_t, k) => String(k) });
  return { Room, RoomEvent: names, TrackEvent: names, Track: { Kind: names }, ConnectionQuality: names };
});
const mockLog = (s: string) => { log.push(s); };
const mockFinish = (f: () => void) => { finish.push(f); };
const settle = async () => { for (let i = 0; i < 10; i++) await Promise.resolve(); };
const events = { otherSide() {}, reconnecting() {}, reconnected() {}, closed() {}, quality() {}, micLost() {} };
beforeEach(() => { log.length = 0; finish = []; });

test("joining opens no microphone, and a mute waits for a microphone that is starting", async () => {
  const media = new LiveKitMedia();
  await media.open("ws://x", "t", events);
  expect(log).toEqual([]);
  const on = media.mute(false), off = media.mute(true);
  await settle();
  expect(log).toEqual(["start true"]);
  finish.shift()!();
  await settle();
  finish.shift()!();
  await Promise.all([on, off]);
  expect(log).toEqual(["start true", "done true", "start false", "done false"]);
});
test("a microphone that starts after the call ended is stopped", async () => {
  const media = new LiveKitMedia();
  await media.open("ws://x", "t", events);
  const on = media.mute(false);
  await settle();
  await media.close();
  finish.shift()!();
  await on;
  expect(log).toEqual(["start true", "done true", "stopped"]);
});
