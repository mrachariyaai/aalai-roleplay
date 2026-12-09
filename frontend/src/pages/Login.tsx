import { FormEvent, useState } from "react";
import { api, User } from "../api";
import { useT } from "../i18n";
import { useApp } from "../context";

export default function Login() {
  const t = useT();
  const { login } = useApp();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [f, setF] = useState({ email: "", password: "", name: "", team: "General" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault(); setErr(""); setBusy(true);
    try {
      const r = await api.post<{ token: string; user: User }>(mode === "login" ? "/auth/login" : "/auth/register", f);
      login(r.token, r.user);
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  };
  const demo = (email: string, password: string) => setF({ ...f, email, password });

  return (
    <div className="auth-page">
      <div className="auth-hero">
        <div className="logo big">aalai<span>roleplay</span></div>
        <h1>{t("Practice real conversations with AI personas.")}</h1>
        <p>{t("Voice-first roleplay simulations for sales, service, leadership, interviews, healthcare and collections — in English and 10 Indian languages, with instant, rubric-based coaching.")}</p>
        <ul>
          <li>🎙️ {t("Speak naturally — Sarvam AI speech recognition & lifelike voices")}</li>
          <li>🧠 {t("Realistic personas with hidden objections, moods and difficulty levels")}</li>
          <li>📊 {t("Scorecards, talk-ratio, filler words, better-response suggestions")}</li>
          <li>👥 {t("Assign practice, track team skill gaps and leaderboards")}</li>
        </ul>
      </div>
      <form className="auth-card" onSubmit={submit}>
        <div className="tabs">
          <button type="button" className={mode === "login" ? "active" : ""} onClick={() => setMode("login")}>{t("Sign in")}</button>
          <button type="button" className={mode === "register" ? "active" : ""} onClick={() => setMode("register")}>{t("Create account")}</button>
        </div>
        {mode === "register" && <label>{t("Full name")}<input required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>}
        <label>{t("Email")}<input required type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></label>
        <label>{t("Password")}<input required type="password" minLength={6} value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></label>
        {mode === "register" && <label>{t("Team")}<input value={f.team} onChange={(e) => setF({ ...f, team: e.target.value })} /></label>}
        {err && <div className="error">{err}</div>}
        <button className="primary" disabled={busy}>{busy ? t("Please wait…") : mode === "login" ? t("Sign in") : t("Create account")}</button>
        {mode === "login" && (
          <div className="demo">
            <small>{t("Demo accounts:")}</small>
            <button type="button" className="link" onClick={() => demo("learner@aalai.local", "learner123")}>{t("Learner")}</button>
            <button type="button" className="link" onClick={() => demo("manager@aalai.local", "manager123")}>{t("Manager")}</button>
            <button type="button" className="link" onClick={() => demo("admin@aalai.local", "admin123")}>{t("Admin")}</button>
          </div>
        )}
      </form>
    </div>
  );
}
