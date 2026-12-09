import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, ApiError, ComplianceAlert, SessionData, Turn, TurnResult } from "../api";
import { browserRecognizer, Recorder, speak, stopSpeaking } from "../audio";
import { LiveMsg, LiveVoice } from "../live";
import { useApp } from "../context";
import { useT } from "../i18n";
import { Loading, MOOD_EMOJI } from "../components/ui";
import PersonaAvatar from "../components/PersonaAvatar";

type Phase = "idle" | "recording" | "thinking" | "speaking" | "evaluating" | "listening" | "user";
type Mode = "live" | "ptt";
type UITurn = Turn & { streaming?: boolean; interrupted?: boolean };

export default function Roleplay() {
  const tr = useT();
  const { id } = useParams();
  const nav = useNavigate();
  const { meta } = useApp();
  const [sess, setSess] = useState<SessionData | null>(null);
  const [turns, setTurns] = useState<UITurn[]>([]);
  const [phase, setPhase] = useState<Phase>("idle");
  const [mode, setMode] = useState<Mode>("ptt");
  const [mood, setMood] = useState("neutral");
  const [text, setText] = useState("");
  const [partial, setPartial] = useState("");
  const [hint, setHint] = useState<{ tip: string; example: string } | null>(null);
  const [alerts, setAlerts] = useState<ComplianceAlert[]>([]);
  const alertTimer = useRef<number>();
  const showAlerts = (a: ComplianceAlert[]) => {  // stable: only touches a setter and a ref
    setAlerts(a);
    window.clearTimeout(alertTimer.current);
    alertTimer.current = window.setTimeout(() => setAlerts([]), 10000);
  };
  const [over, setOver] = useState(false);
  const [err, setErr] = useState("");
  const [elapsed, setElapsed] = useState(0);
  const [level, setLevel] = useState(0);
  const [latency, setLatency] = useState<number | null>(null);
  const [muted, setMuted] = useState(false);
  const [liveOn, setLiveOn] = useState(false);
  const rec = useRef<Recorder | null>(null);
  const browserSR = useRef<ReturnType<typeof browserRecognizer>>(null);
  const live = useRef<LiveVoice | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const voiceMode = meta?.providers.voice === "sarvam" || meta?.providers.voice === "openai" ? "server" : "browser";
  const liveAvailable = !!meta?.providers.live_voice;

  useEffect(() => { if (liveAvailable) setMode("live"); }, [liveAvailable]);

  useEffect(() => {
    api.get<SessionData>(`/sessions/${id}`).then((s) => {
      if (s.status !== "ACTIVE") { nav(`/report/${id}`, { replace: true }); return; }
      setSess(s); setTurns(s.turns ?? []); setMood(s.persona_mood);
      const raw = sessionStorage.getItem(`opening_${id}`);
      if (raw) {
        sessionStorage.removeItem(`opening_${id}`);
        const o = JSON.parse(raw);
        setPhase("speaking");
        speak(o.audios, o.text, s.language).finally(() => setPhase((p) => (p === "speaking" ? "idle" : p)));
      }
    });
    return () => { stopSpeaking(); live.current?.close(); };
  }, [id, nav]);

  useEffect(() => {
    if (!sess) return;
    const start = new Date(sess.started_at).getTime();
    const t = setInterval(() => setElapsed(Math.floor((Date.now() - start) / 1000)), 1000);
    return () => clearInterval(t);
  }, [sess]);

  useEffect(() => { bottom.current?.scrollIntoView({ behavior: "smooth" }); }, [turns, phase, partial]);

  useEffect(() => {
    if (phase !== "recording") return;
    const t = setInterval(() => setLevel(rec.current?.getLevel() ?? 0), 80);
    return () => clearInterval(t);
  }, [phase]);

  // ------------------------------------------------------------------ live (streaming + barge-in)
  const onLive = useCallback((m: LiveMsg) => {
    switch (m.type) {
      case "vad":
        if (m.state === "start") setPhase("user");
        break;
      case "transcript":
        setPartial(m.text);
        break;
      case "compliance_alert":
        showAlerts(m.alerts);
        break;
      case "learner_final":
        setPartial("");
        setHint(null);
        setTurns((ts) => [...ts, { id: Date.now(), speaker: "learner", text: m.text }]);
        setPhase("thinking");
        break;
      case "persona_delta":
        setTurns((ts) => {
          const last = ts[ts.length - 1];
          if (last?.streaming) return [...ts.slice(0, -1), { ...last, text: last.text + m.text }];
          return [...ts, { id: -m.epoch - 1, speaker: "persona", text: m.text, streaming: true }];
        });
        break;
      case "audio":
        setPhase("speaking");
        break;
      case "latency":
        setLatency(m.first_audio_ms);
        break;
      case "interrupt":
        setPhase("user");
        setTurns((ts) => {
          if (ts.some((t) => t.streaming)) return ts.map((t) => (t.streaming ? { ...t, streaming: false, interrupted: true } : t));
          const last = ts[ts.length - 1]; // reply fully received but cut off while still playing
          return last?.speaker === "persona" ? [...ts.slice(0, -1), { ...last, interrupted: true }] : ts;
        });
        break;
      case "persona_done":
        setTurns((ts) => {
          const last = ts[ts.length - 1];
          const done: UITurn = { id: Date.now(), speaker: "persona", text: m.text || last?.text || "", mood: m.mood, interrupted: !!m.interrupted };
          if (last?.speaker === "persona" && (last.streaming || last.interrupted)) return [...ts.slice(0, -1), { ...done, text: done.text || last.text }];
          return m.text ? [...ts, done] : ts;
        });
        if (m.mood) setMood(m.mood);
        if (m.conversation_over) { setOver(true); live.current?.setMuted(true); }
        setPhase((p) => (p === "thinking" ? "listening" : p));
        break;
      case "error":
        setErr(m.message || m.code);
        break;
    }
  }, []);

  const startLive = async () => {
    setErr("");
    stopSpeaking();
    const lv = new LiveVoice(id!, sess!.language, {
      onMessage: onLive,
      onPlaying: (p) => setPhase((ph) => (p ? "speaking" : ph === "speaking" ? "listening" : ph)),
      onLevel: setLevel,
      onClose: (reason) => { setLiveOn(false); if (!reason.startsWith("closed (1000")) setErr(`Live voice disconnected: ${reason}`); },
    });
    try {
      await lv.start();
      live.current = lv;
      setLiveOn(true);
      setPhase("listening");
    } catch (e) {
      lv.close();
      setErr((e as Error).message || tr("Microphone permission denied."));
    }
  };

  const stopLive = () => { live.current?.close(); live.current = null; setLiveOn(false); setPhase("idle"); };

  const switchMode = (m: Mode) => { if (m !== "live") stopLive(); setMode(m); };

  // ------------------------------------------------------------------ push-to-talk (REST)
  if (!sess) return <Loading />;
  const sc = sess.scenario!;
  const learnerTurns = turns.filter((t) => t.speaker === "learner").length;
  const timeLeft = sc.duration_minutes * 60 - elapsed;

  const handleResult = async (r: TurnResult) => {
    if (r.compliance_alerts?.length) showAlerts(r.compliance_alerts);
    if (r.no_speech || !r.reply) { setErr(tr("We didn't catch that — please try again, a little closer to the mic.")); setPhase("idle"); return; }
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
    if (mode === "live" && live.current) { live.current.sendText(msg); return; }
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
        if (voiceMode === "server") { rec.current = new Recorder(); await rec.current.start(); }
        else {
          browserSR.current = browserRecognizer(sess.language);
          if (!browserSR.current) { setErr(tr("Voice input needs Sarvam STT configured on the server, or a Chromium-based browser. Type your reply instead.")); return; }
          browserSR.current.start();
        }
        setPhase("recording");
      } catch { setErr(tr("Microphone permission denied.")); }
      return;
    }
    setPhase("thinking");
    if (voiceMode === "server" && rec.current) {
      const { blob, ms, ext } = await rec.current.stop();
      if (ms < 500) { setPhase("idle"); return; }
      const fd = new FormData();
      fd.append("audio", blob, `turn.${ext}`);
      fd.append("audio_ms", String(ms));
      try { await handleResult(await api.post<TurnResult>(`/sessions/${id}/turn/audio`, fd)); }
      catch (e) { setErr(e instanceof ApiError ? e.message : tr("Voice turn failed")); setPhase("idle"); }
    } else if (browserSR.current) {
      const said = await browserSR.current.stop();
      if (!said) { setErr(tr("We didn't catch that — try again.")); setPhase("idle"); return; }
      await sendText(said);
    }
  };

  const getHint = async () => {
    try { setHint(await api.post(`/sessions/${id}/hint`)); } catch (e) { setErr((e as Error).message); }
  };

  const finish = async () => {
    stopSpeaking();
    stopLive();
    setPhase("evaluating");
    try { await api.post(`/sessions/${id}/end`); nav(`/report/${id}`, { replace: true }); }
    catch (e) { setErr((e as Error).message); setPhase("idle"); }
  };

  const onSubmit = (e: FormEvent) => { e.preventDefault(); const m = text; setText(""); sendText(m); };
  const fmt = (s: number) => `${s < 0 ? "-" : ""}${Math.floor(Math.abs(s) / 60)}:${String(Math.abs(s) % 60).padStart(2, "0")}`;
  const busy = phase === "thinking" && mode === "ptt";

  if (phase === "evaluating") return (
    <div className="evaluating"><div className="spinner" /><h2>{tr("Analysing your conversation…")}</h2><p className="muted">{tr("Scoring against the rubric and preparing personalised coaching.")}</p></div>
  );

  const phaseLabel: Record<Phase, string> = {
    idle: over ? tr("Conversation ended") : tr("Your turn"), recording: tr("Listening to you…"), thinking: tr("Thinking…"),
    speaking: mode === "live" ? tr("Speaking… (just talk to interrupt)") : tr("Speaking…"), evaluating: "", listening: over ? tr("Conversation ended") : tr("Listening — go ahead"),
    user: tr("You're speaking…"),
  };

  return (
    <div className="room">
      <section className="stage">
        <div className="stage-head">
          <div><b>{sc.title}</b><small className="muted"> · {sc.learner_role}</small></div>
          <div className={`timer ${timeLeft < 60 ? "low" : ""}`}>⏱ {fmt(timeLeft)} · {learnerTurns}/{sc.max_turns} turns</div>
        </div>
        <div className="mode-switch" role="tablist">
          <button className={mode === "live" ? "active" : ""} disabled={!liveAvailable} onClick={() => switchMode("live")}
            title={liveAvailable ? tr("Hands-free streaming voice — interrupt any time") : tr("Needs SARVAM_API_KEY on the server")}>🎧 {tr("Live (hands-free)")}</button>
          <button className={mode === "ptt" ? "active" : ""} onClick={() => switchMode("ptt")}>🎙️ {tr("Push-to-talk")}</button>
        </div>
        <div className={`persona-stage ${phase}`}>
          <PersonaAvatar personaId={sc.avatar_version != null ? sc.persona_id : null} version={sc.avatar_version ?? undefined} name={sc.persona_name} mood={mood} speaking={phase === "speaking"} size="xl" />
          <h2>{sc.persona_name}</h2>
          <p className="muted">{sc.persona_role}</p>
          <div className="mood">{MOOD_EMOJI[mood] ?? "😐"} <span>{mood}</span></div>
          <div className="phase-label">{phaseLabel[phase]}</div>
          {mode === "live" && latency != null && <small className="muted">response latency {latency} ms</small>}
        </div>

        {mode === "live" ? (
          <div className="controls">
            {!liveOn ? (
              <button className="mic" onClick={startLive} disabled={over} aria-label={tr("Start live conversation")}>🎧</button>
            ) : (
              <button className={`mic live ${phase === "user" ? "rec" : ""}`} onClick={() => { const m = !muted; setMuted(m); live.current?.setMuted(m); }}
                style={{ boxShadow: !muted ? `0 0 0 ${4 + level * 26}px rgba(91,75,255,.22)` : undefined }} aria-label={muted ? tr("Unmute") : tr("Mute")}>
                {muted ? "🔇" : "🎙️"}
              </button>
            )}
            <div className="control-side">
              {liveOn && phase === "speaking" && <button className="ghost" onClick={() => live.current?.interrupt()}>✋ {tr("Interrupt")}</button>}
              <button className="ghost" onClick={getHint} disabled={over}>💡 {tr("Coach hint")}</button>
              <button className="danger" onClick={finish} disabled={learnerTurns === 0}>{tr("End & get feedback")}</button>
            </div>
          </div>
        ) : (
          <div className="controls">
            <button className={`mic ${phase === "recording" ? "rec" : ""}`} onClick={toggleMic} disabled={busy || over}
              style={{ boxShadow: phase === "recording" ? `0 0 0 ${6 + level * 24}px rgba(239,68,68,.25)` : undefined }}
              aria-label={phase === "recording" ? tr("Stop and send") : tr("Start speaking")}>
              {phase === "recording" ? "■" : "🎙️"}
            </button>
            <div className="control-side">
              <button className="ghost" onClick={getHint} disabled={phase !== "idle" || over}>💡 {tr("Coach hint")}</button>
              <button className="danger" onClick={finish} disabled={busy || learnerTurns === 0}>{tr("End & get feedback")}</button>
            </div>
          </div>
        )}
        {mode === "live" && !liveOn && !over && <p className="muted center-text">{tr("Tap 🎧 to start. Talk naturally — the persona answers when you pause, and you can interrupt it any time. Headphones recommended.")}</p>}

        {alerts.length > 0 && (
          <div className="compliance-alert" role="alert">
            <strong>⚖️ {tr("Compliance warning")}</strong>
            {alerts.map((a) => <div key={a.rule_id}>“{a.phrase}” — {a.text}{a.severity === "critical" ? ` (${tr("automatic fail")})` : ""}</div>)}
            <small>{tr("Correct yourself now: the final check looks at the whole call.")}</small>
          </div>
        )}
        <form className="text-input" onSubmit={onSubmit}>
          <input placeholder={tr("…or type your reply")} value={text} onChange={(e) => setText(e.target.value)} disabled={busy || phase === "recording" || over || (mode === "live" && !liveOn)} />
          <button className="primary" disabled={!text.trim() || busy || over || (mode === "live" && !liveOn)}>{tr("Send")}</button>
        </form>
        {err && <div className="error">{err}</div>}
        {over && <div className="banner">{tr("The conversation has concluded.")} <button className="primary" onClick={finish}>{tr("Get my feedback →")}</button></div>}
        {hint && <div className="hint"><b>💡 {hint.tip}</b><p>{tr("Try:")} <i>“{hint.example}”</i></p></div>}
      </section>
      <section className="transcript">
        <h3>{tr("Live transcript")}</h3>
        <div className="objective"><small>{tr("Objective")}</small><p>{sc.learner_objective}</p></div>
        {turns.map((t, i) => (
          <div key={`${t.id}-${i}`} className={`bubble ${t.speaker} ${t.interrupted ? "cut" : ""}`}>
            <small>{t.speaker === "persona" ? sc.persona_name : tr("You")}{t.mood && t.speaker === "persona" ? ` · ${MOOD_EMOJI[t.mood] ?? ""}` : ""}{t.interrupted ? ` · ${tr("interrupted")}` : ""}</small>
            <p>{t.text}{t.streaming && <span className="caret">▍</span>}</p>
          </div>
        ))}
        {partial && <div className="bubble learner partial"><small>You (live)</small><p>{partial}</p></div>}
        {phase === "thinking" && <div className="bubble persona typing"><span /><span /><span /></div>}
        <div ref={bottom} />
      </section>
    </div>
  );
}
