// Audio helpers: Sarvam base64 WAV playback queue, browser TTS fallback, push-to-talk recorder, Web Speech STT fallback.

let current: HTMLAudioElement | null = null;
let cancelled = false;

export function stopSpeaking() {
  cancelled = true;
  current?.pause();
  current = null;
  window.speechSynthesis?.cancel();
}

/** Play Sarvam clips sequentially; if none were returned, speak with the browser's voice. */
export async function speak(audios: string[] | undefined, text: string, lang: string): Promise<void> {
  stopSpeaking();
  cancelled = false;
  if (audios && audios.length) {
    for (const b64 of audios) {
      if (cancelled) return;
      await new Promise<void>((resolve) => {
        const a = new Audio(`data:audio/wav;base64,${b64}`);
        current = a;
        a.onended = () => resolve();
        a.onerror = () => resolve();
        a.play().catch(() => resolve());
      });
    }
    return;
  }
  if (!("speechSynthesis" in window) || !text) return;
  await new Promise<void>((resolve) => {
    const u = new SpeechSynthesisUtterance(text);
    u.lang = lang;
    const v = speechSynthesis.getVoices().find((x) => x.lang.replace("_", "-").startsWith(lang.slice(0, 2)));
    if (v) u.voice = v;
    u.onend = () => resolve();
    u.onerror = () => resolve();
    speechSynthesis.speak(u);
  });
}

/** Push-to-talk recorder using MediaRecorder (webm/opus where supported). */
export class Recorder {
  private rec: MediaRecorder | null = null;
  private chunks: Blob[] = [];
  private started = 0;
  private stream: MediaStream | null = null;
  level = 0;
  private analyser: AnalyserNode | null = null;
  private ctx: AudioContext | null = null;

  async start() {
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"].find((m) => MediaRecorder.isTypeSupported(m));
    this.rec = new MediaRecorder(this.stream, mime ? { mimeType: mime } : undefined);
    this.chunks = [];
    this.rec.ondataavailable = (e) => e.data.size && this.chunks.push(e.data);
    this.rec.start(250);
    this.started = performance.now();
    this.ctx = new AudioContext();
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 256;
    this.ctx.createMediaStreamSource(this.stream).connect(this.analyser);
  }

  /** Current input volume 0..1 (for the mic animation). */
  getLevel(): number {
    if (!this.analyser) return 0;
    const d = new Uint8Array(this.analyser.frequencyBinCount);
    this.analyser.getByteFrequencyData(d);
    return Math.min(1, d.reduce((a, b) => a + b, 0) / d.length / 80);
  }

  async stop(): Promise<{ blob: Blob; ms: number; ext: string }> {
    const rec = this.rec!;
    const done = new Promise<void>((r) => (rec.onstop = () => r()));
    rec.stop();
    await done;
    this.stream?.getTracks().forEach((t) => t.stop());
    this.ctx?.close();
    const type = rec.mimeType || "audio/webm";
    const ext = type.includes("ogg") ? "ogg" : type.includes("mp4") ? "m4a" : "webm";
    return { blob: new Blob(this.chunks, { type }), ms: Math.round(performance.now() - this.started), ext };
  }
}

/** Browser speech recognition fallback (used only when Sarvam STT is not configured). */
export function browserRecognizer(lang: string): { start: () => void; stop: () => Promise<string> } | null {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const SR = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
  if (!SR) return null;
  const r = new SR();
  r.lang = lang;
  r.continuous = true;
  r.interimResults = false;
  let text = "";
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  r.onresult = (e: any) => { for (let i = e.resultIndex; i < e.results.length; i++) if (e.results[i].isFinal) text += e.results[i][0].transcript + " "; };
  return {
    start: () => { text = ""; r.start(); },
    stop: () => new Promise((resolve) => { r.onend = () => resolve(text.trim()); r.stop(); }),
  };
}
