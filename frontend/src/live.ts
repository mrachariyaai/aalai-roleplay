// Live, hands-free voice: streams 16 kHz PCM mic audio to the backend over a WebSocket and plays the
// persona's streamed PCM audio gaplessly. Barge-in happens on two paths:
//   1. locally: if the mic picks up the learner while the persona is audible, playback stops at once;
//   2. server-side: the speech recognizer's start-of-speech event (Sarvam or OpenAI) cancels generation and sends {"type":"interrupt"}.
import { auth } from "./api";

export type LiveMsg =
  | { type: "ready"; end_of_turn_ms: number; tts_sample_rate: number }
  | { type: "vad"; state: "start" | "end" }
  | { type: "transcript"; text: string }
  | { type: "learner_final"; text: string; turns_used: number }
  | { type: "persona_delta"; epoch: number; text: string }
  | { type: "audio"; epoch: number; data: string; content_type: string; sample_rate: number }
  | { type: "latency"; first_audio_ms: number }
  | { type: "interrupt"; epoch: number; source: string }
  | { type: "persona_done"; epoch: number; text: string; mood?: string; interrupted?: boolean;
      conversation_over?: boolean; limit_reached?: boolean; tts?: string; first_audio_ms?: number | null }
  | { type: "compliance_alert"; alerts: import("./api").ComplianceAlert[] }
  | { type: "error"; code: string; message: string };

export interface LiveCallbacks {
  onMessage: (m: LiveMsg) => void;
  onPlaying: (playing: boolean) => void;
  onLevel: (level: number) => void;
  onClose: (reason: string) => void;
}

const TARGET_RATE = 16000;

// AudioWorklet: downsample mic audio to 16 kHz PCM16 and report loudness, every ~40 ms.
const WORKLET = `
class PcmCapture extends AudioWorkletProcessor {
  constructor(opts) {
    super();
    this.ratio = sampleRate / ${TARGET_RATE};
    this.acc = []; this.pos = 0; this.frame = Math.round(${TARGET_RATE} * 0.04);
  }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    // simple averaging decimator
    while (this.pos < ch.length) {
      const start = Math.floor(this.pos), end = Math.min(ch.length, Math.floor(this.pos + this.ratio));
      let s = 0, n = 0;
      for (let i = start; i < end; i++) { s += ch[i]; n++; }
      this.acc.push(n ? s / n : ch[start]);
      this.pos += this.ratio;
    }
    this.pos -= ch.length;
    if (this.acc.length >= this.frame) {
      const f = this.acc.splice(0, this.frame);
      const pcm = new Int16Array(f.length);
      let sq = 0;
      for (let i = 0; i < f.length; i++) {
        const v = Math.max(-1, Math.min(1, f[i]));
        sq += v * v;
        pcm[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
      }
      this.port.postMessage({ pcm: pcm.buffer, rms: Math.sqrt(sq / f.length) }, [pcm.buffer]);
    }
    return true;
  }
}
registerProcessor("pcm-capture", PcmCapture);
`;

function b64ToBytes(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

/** Strip a WAV header if present and return little-endian PCM16 samples. */
function toPcm16(bytes: Uint8Array): Int16Array {
  let off = 0;
  if (bytes.length > 44 && String.fromCharCode(...bytes.slice(0, 4)) === "RIFF") {
    off = 12;
    const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    while (off + 8 <= bytes.length) {
      const id = String.fromCharCode(...bytes.slice(off, off + 4));
      const size = dv.getUint32(off + 4, true);
      if (id === "data") { off += 8; break; }
      off += 8 + size;
    }
  }
  const len = Math.floor((bytes.length - off) / 2);
  const copy = new Uint8Array(len * 2);
  copy.set(bytes.subarray(off, off + len * 2));
  return new Int16Array(copy.buffer);
}

export class LiveVoice {
  private ws: WebSocket | null = null;
  private micCtx: AudioContext | null = null;
  private playCtx: AudioContext | null = null;
  private stream: MediaStream | null = null;
  private node: AudioWorkletNode | null = null;
  private sources = new Set<AudioBufferSourceNode>();
  private nextTime = 0;
  private epoch = 0;
  private outBuf: Int16Array[] = [];
  private outLen = 0;
  private loudFrames = 0;
  private noiseFloor = 0.01;
  private browserSpeaking = false;
  muted = false;
  playing = false;

  constructor(private sessionId: string, private lang: string, private cb: LiveCallbacks) {}

  async start(): Promise<void> {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    });
    this.micCtx = new AudioContext();
    this.playCtx = new AudioContext();
    const url = URL.createObjectURL(new Blob([WORKLET], { type: "application/javascript" }));
    await this.micCtx.audioWorklet.addModule(url);
    URL.revokeObjectURL(url);
    this.node = new AudioWorkletNode(this.micCtx, "pcm-capture");
    this.node.port.onmessage = (e) => this.onMicFrame(new Int16Array(e.data.pcm), e.data.rms);
    this.micCtx.createMediaStreamSource(this.stream).connect(this.node);

    const proto = location.protocol === "https:" ? "wss" : "ws";
    this.ws = new WebSocket(`${proto}://${location.host}/api/v1/sessions/${this.sessionId}/live?token=${encodeURIComponent(auth.token ?? "")}`);
    this.ws.binaryType = "arraybuffer";
    this.ws.onmessage = (e) => this.onServer(JSON.parse(e.data));
    this.ws.onclose = (e) => this.cb.onClose(e.reason || `closed (${e.code})`);
    await new Promise<void>((resolve, reject) => {
      this.ws!.onopen = () => resolve();
      this.ws!.onerror = () => reject(new Error("Could not open the live voice connection"));
    });
  }

  setMuted(m: boolean) { this.muted = m; }

  sendText(text: string) { this.send({ type: "text", text }); }

  /** Stop the persona locally (e.g. a "skip" button) and tell the server. */
  interrupt() {
    this.send({ type: "barge_in" }); // before "playback ended", so the server knows it was cut off mid-playback
    this.stopPlayback();
  }

  close() {
    this.stopPlayback();
    this.ws?.close();
    this.node?.disconnect();
    this.stream?.getTracks().forEach((t) => t.stop());
    this.micCtx?.close();
    this.playCtx?.close();
  }

  // ---------------------------------------------------------------- mic
  private onMicFrame(pcm: Int16Array, rms: number) {
    this.cb.onLevel(Math.min(1, rms * 6));
    if (this.muted) return;
    // local barge-in: learner audible over the persona for ~120 ms
    if (this.playing || this.browserSpeaking) {
      const threshold = Math.max(0.035, this.noiseFloor * 4);
      this.loudFrames = rms > threshold ? this.loudFrames + 1 : 0;
      if (this.loudFrames >= 3) {
        this.loudFrames = 0;
        this.interrupt();
      }
    } else {
      this.noiseFloor = this.noiseFloor * 0.95 + Math.min(rms, 0.05) * 0.05;
    }
    this.outBuf.push(pcm);
    this.outLen += pcm.length;
    if (this.outLen >= TARGET_RATE * 0.1 && this.ws?.readyState === WebSocket.OPEN) {
      const all = new Int16Array(this.outLen);
      let o = 0;
      for (const p of this.outBuf) { all.set(p, o); o += p.length; }
      this.outBuf = []; this.outLen = 0;
      this.ws.send(all.buffer);
    }
  }

  // ---------------------------------------------------------------- server
  private onServer(m: LiveMsg) {
    if (m.type === "interrupt") {
      this.epoch = Math.max(this.epoch, m.epoch);
      this.stopPlayback();
    } else if (m.type === "audio") {
      if (m.epoch < this.epoch) return; // stale audio from an interrupted reply
      this.epoch = m.epoch;
      this.playPcm(m.data, m.sample_rate);
    } else if (m.type === "persona_done" && m.tts === "browser" && !m.interrupted && m.text) {
      this.speakWithBrowser(m.text);
    }
    this.cb.onMessage(m);
  }

  private send(obj: unknown) {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(obj));
  }

  // ---------------------------------------------------------------- playback
  private setPlaying(p: boolean) {
    if (p === this.playing) return;
    this.playing = p;
    this.send({ type: "playback", state: p ? "started" : "ended" });
    this.cb.onPlaying(p);
  }

  private playPcm(b64: string, rate: number) {
    const ctx = this.playCtx!;
    if (ctx.state === "suspended") ctx.resume();
    const pcm = toPcm16(b64ToBytes(b64));
    if (!pcm.length) return;
    const buf = ctx.createBuffer(1, pcm.length, rate);
    const ch = buf.getChannelData(0);
    for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 0x8000;
    const src = ctx.createBufferSource();
    src.buffer = buf;
    src.connect(ctx.destination);
    const at = Math.max(ctx.currentTime + 0.03, this.nextTime);
    src.start(at);
    this.nextTime = at + buf.duration;
    this.sources.add(src);
    this.setPlaying(true);
    src.onended = () => {
      this.sources.delete(src);
      if (!this.sources.size) this.setPlaying(false);
    };
  }

  private stopPlayback() {
    for (const s of this.sources) { s.onended = null; try { s.stop(); } catch { /* already stopped */ } }
    this.sources.clear();
    this.nextTime = 0;
    if (this.browserSpeaking) { speechSynthesis.cancel(); this.browserSpeaking = false; }
    this.setPlaying(false);
  }

  private speakWithBrowser(text: string) {
    if (!("speechSynthesis" in window)) return;
    const u = new SpeechSynthesisUtterance(text);
    u.lang = this.lang;
    u.onstart = () => { this.browserSpeaking = true; this.send({ type: "playback", state: "started" }); this.cb.onPlaying(true); };
    u.onend = () => { this.browserSpeaking = false; this.send({ type: "playback", state: "ended" }); this.cb.onPlaying(false); };
    speechSynthesis.speak(u);
  }
}
