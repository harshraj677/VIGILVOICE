let context: AudioContext | null = null;

export function unlockSound() {
  context ??= new AudioContext();
  void context.resume();
}
/** Two short tones; three higher ones for a critical alert. */
export function chime(critical: boolean) {
  try {
    unlockSound();
    const ctx = context!;
    (critical ? [880, 660, 880] : [520, 660]).forEach((hz, i) => {
      const at = ctx.currentTime + 0.02 + i * 0.2;
      const tone = ctx.createOscillator();
      const gain = ctx.createGain();
      tone.frequency.value = hz;
      gain.gain.setValueAtTime(0.0001, at);
      gain.gain.exponentialRampToValueAtTime(critical ? 0.35 : 0.2, at + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.17);
      tone.connect(gain).connect(ctx.destination);
      tone.start(at);
      tone.stop(at + 0.18);
    });
  } catch { /* no audio device: the banner still shows */ }
}
