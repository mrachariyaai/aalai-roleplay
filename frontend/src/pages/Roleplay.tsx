import { FormEvent, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, ApiError, SessionData, Turn, TurnResult } from "../api";
import { browserRecognizer, Recorder, speak, stopSpeaking } from "../audio";
import { useApp } from "../context";
import { Loading, MOOD_EMOJI } from "../components/ui";

type Phase = "idle" | "recording" | "thinking" | "speaking" | "evaluating";

export default function Roleplay() {
  const { id } = useParams();
  const nav = useNavigate();
  const { meta } = useApp();
  const [sess, setSess] = useState<SessionData | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [phase, setPhase] = useState<Phase>("idle");
  const [mood, setMood] = useState("neutral");
  const [text, setText] = useState("");
  const [hint, setHint] = useState<{ tip: string; example: string } | null>(null);
  const [over, setOver] = useState(false);
  const [err, setErr] = useState("");
  const [elapsed, setElapsed] = useState(0);
  const [level, setLevel] = useState(0);
  const rec = useRef<Recorder | null>(null);
  const browserSR = useRef<ReturnType<typeof browserRecognizer>>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const voiceMode = meta?.providers.voice === "sarvam" ? "sarvam" : "browser";

  useEffect(() => {
    api.get<SessionData>(`/sessions/${id}`).then((s) => {
      if (s.status !== "ACTIVE") { nav(`/report/${id}`, { replace: true }); return; }
      setSess(s); setTurns(s.turns ?? []); setMood(s.persona_mood);
      const raw = sessionStorage.getItem(`opening_${id}`);
      if (raw) {
        sessionStorage.removeItem(`opening_${id}`);
        const o = JSON.parse(raw);
        setPhase("speaking");
        speak(o.audios, o.text, s.language).finally(() => setPhase("idle"));
      }
    });
    return () => stopSpeaking();
  }, [id, nav]);

  useEffect(() => {
    if (!sess) return;
    const start = new Date(sess.started_at).getTime();
    const t = setInterval(() => setElapsed(Math.floor((Date.now() - start) / 1000)), 1000);
    return () => clearInterval(t);
  }, [sess]);

  useEffect(() => { bottom.current?.scrollIntoView({ behavior: "smooth" }); }, [turns, phase]);

  useEffect(() => {
    if (phase !== "recording") return;
    const t = setInterval(() => setLevel(rec.current?.getLevel() ?? 0), 80);
    return () => clearInterval(t);
  }, [phase]);

  if (!sess) return <Loading />;
  const sc = sess.scenario!;
  const learnerTurns = turns.filter((t) => t.speaker === "learner").length;
  const timeLeft = sc.duration_minutes * 60 - elapsed;

  const handleResult = async (r: TurnResult) => {
    if (r.no_speech || !r.reply) { setErr("We didn't catch that — please try again, a little closer to the mic."); setPhase("idle"); return; }
    setTurns((ts) => [...ts, { id: Date.now(), speaker: "learner", text: r.learner_text }, { id: Date.now() + 1, speaker: "persona", text: r.reply!, mood: r.mood }]);
    setMood(r.mood ?? "neutral");
    setHint(null);
    setPhase("speaking");
    await speak(r.audios, r.reply, sess.language);
    setPhase("idle");
    if (r.conversation_over) setOver(true);
  };

  const sendText = async (msg: string, audio_ms?: number) => {
    if (!msg.trim()) return;
    setErr(""); setPhase("thinking");
    setTurns((ts) => [...ts, { id: -1, speaker: "learner", text: msg }]);
    try {
      const r = await api.post<TurnResult>(`/sessions/${id}/turn`, { text: msg, audio_ms });
      setTurns((ts) => ts.filter((t) => t.id !== -1));
      await handleResult(r);
    } catch (e) { setTurns((ts) => ts.filter((t) => t.id !== -1)); setErr((e as Error).message); setPhase("idle"); }
  };

  const toggleMic = async () => {
    setErr("");
    stopSpeaking();
    if (phase === "speaking") setPhase("idle");
    if (phase !== "recording") {
      try {
        if (voiceMode === "sarvam") { rec.current = new Recorder(); await rec.current.start(); }
        else {
          browserSR.current = browserRecognizer(sess.language);
          if (!browserSR.current) { setErr("Voice input needs Sarvam STT configured on the server, or a Chromium-based browser. Type your reply instead."); return; }
          browserSR.current.start();
        }
        setPhase("recording");
      } catch { setErr("Microphone permission denied."); }
      return;
    }
    setPhase("thinking");
    if (voiceMode === "sarvam" && rec.current) {
      const { blob, ms, ext } = await rec.current.stop();
      if (ms < 500) { setPhase("idle"); return; }
      const fd = new FormData();
      fd.append("audio", blob, `turn.${ext}`);
      fd.append("audio_ms", String(ms));
      try { await handleResult(await api.post<TurnResult>(`/sessions/${id}/turn/audio`, fd)); }
      catch (e) { setErr(e instanceof ApiError ? e.message : "Voice turn failed"); setPhase("idle"); }
    } else if (browserSR.current) {
      const said = await browserSR.current.stop();
      if (!said) { setErr("We didn't catch that — try again."); setPhase("idle"); return; }
      await sendText(said);
    }
  };

  const getHint = async () => {
    try { setHint(await api.post(`/sessions/${id}/hint`)); } catch (e) { setErr((e as Error).message); }
  };

  const finish = async () => {
    stopSpeaking();
    setPhase("evaluating");
    try { await api.post(`/sessions/${id}/end`); nav(`/report/${id}`, { replace: true }); }
    catch (e) { setErr((e as Error).message); setPhase("idle"); }
  };

  const onSubmit = (e: FormEvent) => { e.preventDefault(); const m = text; setText(""); sendText(m); };
  const fmt = (s: number) => `${s < 0 ? "-" : ""}${Math.floor(Math.abs(s) / 60)}:${String(Math.abs(s) % 60).padStart(2, "0")}`;

  if (phase === "evaluating") return (
    <div className="evaluating"><div className="spinner" /><h2>Analysing your conversation…</h2><p className="muted">Scoring against the rubric and preparing personalised coaching.</p></div>
  );

  return (
    <div className="room">
      <section className="stage">
        <div className="stage-head">
          <div><b>{sc.title}</b><small className="muted"> · {sc.learner_role}</small></div>
          <div className={`timer ${timeLeft < 60 ? "low" : ""}`}>⏱ {fmt(timeLeft)} · {learnerTurns}/{sc.max_turns} turns</div>
        </div>
        <div className={`persona-stage ${phase}`}>
          <div className="avatar xl" style={{ ["--pulse" as string]: phase === "speaking" ? 1 : 0 }}>{sc.persona_name.charAt(0)}</div>
          <h2>{sc.persona_name}</h2>
          <p className="muted">{sc.persona_role}</p>
          <div className="mood">{MOOD_EMOJI[mood] ?? "😐"} <span>{mood}</span></div>
          <div className="phase-label">
            {phase === "speaking" && "Speaking…"}{phase === "thinking" && "Thinking…"}{phase === "recording" && "Listening to you…"}{phase === "idle" && (over ? "Conversation ended" : "Your turn")}
          </div>
        </div>
        <div className="controls">
          <button className={`mic ${phase === "recording" ? "rec" : ""}`} onClick={toggleMic} disabled={phase === "thinking" || over}
            style={{ boxShadow: phase === "recording" ? `0 0 0 ${6 + level * 24}px rgba(239,68,68,.25)` : undefined }}
            aria-label={phase === "recording" ? "Stop and send" : "Start speaking"}>
            {phase === "recording" ? "■" : "🎙️"}
          </button>
          <div className="control-side">
            <button className="ghost" onClick={getHint} disabled={phase !== "idle" || over}>💡 Coach hint</button>
            <button className="danger" onClick={finish} disabled={phase === "thinking" || learnerTurns === 0}>End & get feedback</button>
          </div>
        </div>
        <form className="text-input" onSubmit={onSubmit}>
          <input placeholder="…or type your reply" value={text} onChange={(e) => setText(e.target.value)} disabled={phase === "thinking" || phase === "recording" || over} />
          <button className="primary" disabled={!text.trim() || phase === "thinking" || over}>Send</button>
        </form>
        {err && <div className="error">{err}</div>}
        {over && <div className="banner">The conversation has concluded. <button className="primary" onClick={finish}>Get my feedback →</button></div>}
        {hint && <div className="hint"><b>💡 {hint.tip}</b><p>Try: <i>“{hint.example}”</i></p></div>}
      </section>
      <section className="transcript">
        <h3>Live transcript</h3>
        <div className="objective"><small>Objective</small><p>{sc.learner_objective}</p></div>
        {turns.map((t, i) => (
          <div key={`${t.id}-${i}`} className={`bubble ${t.speaker}`}>
            <small>{t.speaker === "persona" ? sc.persona_name : "You"}{t.mood && t.speaker === "persona" ? ` · ${MOOD_EMOJI[t.mood] ?? ""}` : ""}</small>
            <p>{t.text}</p>
          </div>
        ))}
        {phase === "thinking" && <div className="bubble persona typing"><span /><span /><span /></div>}
        <div ref={bottom} />
      </section>
    </div>
  );
}
