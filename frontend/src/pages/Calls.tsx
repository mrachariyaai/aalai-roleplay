import { FormEvent, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, Scenario } from "../api";
import { useApp } from "../context";
import { useT } from "../i18n";
import { Badge, Card, Loading, scoreColor } from "../components/ui";

export interface CallRow { id: string; title: string; source: string; category: string; language: string; status: string; error: string;
  overall_score: number | null; duration_seconds: number | null; redacted: number; created_at: string; practice_scenario_id: string | null; legal_hold?: boolean; transcript_purged_at?: string | null;
  owner?: { id: string; name: string; team: string } }

const AUDIO = ".mp3,.wav,.m4a,.ogg,.webm,.aac,.flac,.mp4";
const TEXT = ".txt,.vtt,.srt";

export default function Calls() {
  const t = useT();
  const nav = useNavigate();
  const { user, meta } = useApp();
  const isMgr = user?.role !== "learner";
  const [scope, setScope] = useState("mine");
  const [rows, setRows] = useState<CallRow[] | null>(null);
  const [scen, setScen] = useState<Scenario[]>([]);
  const [f, setF] = useState({ title: "", category: "sales", language: user?.preferred_language || "en-IN", rubric_scenario_id: "", text: "", consent: false });
  const [file, setFile] = useState<File | null>(null);
  const [speakers, setSpeakers] = useState<{ label: string; sample: string }[]>([]);
  const [me, setMe] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const load = () => api.get<CallRow[]>(`/calls?scope=${scope}`).then(setRows);
  useEffect(() => { load(); }, [scope]);
  useEffect(() => { api.get<Scenario[]>("/scenarios").then(setScen); }, []);
  useEffect(() => {  // keep the list fresh while something is processing
    if (!rows?.some((r) => r.status === "PROCESSING")) return;
    const h = window.setTimeout(load, 3000); return () => window.clearTimeout(h);
  }, [rows]);

  const detect = async (fl: File | null, text: string) => {
    setSpeakers([]); setMe("");
    if (!fl && !text.trim()) return;
    const fd = new FormData();
    if (fl) fd.append("file", fl); else fd.append("text", text);
    try {
      const r = await api.post<{ speakers: { label: string; sample: string }[] }>("/calls/speakers", fd);
      setSpeakers(r.speakers);
    } catch { /* detection is optional */ }
  };
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setErr(""); setBusy(true);
    const fd = new FormData();
    Object.entries({ ...f, consent: String(f.consent), my_speaker: me }).forEach(([k, v]) => v !== "" && fd.append(k, v as string));
    if (file) fd.append("file", file);
    try {
      const c = await api.post<CallRow>("/calls", fd);
      nav(`/calls/${c.id}`);
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  };
  const isAudio = file && !/\.(txt|vtt|srt)$/i.test(file.name);

  return (
    <>
      <header className="page-head"><div><h1>{t("Real call analysis")}</h1>
        <p className="muted">{t("Upload a real call recording or transcript. It is scored on the same rubric as your roleplays, and you can turn the customer into a practice scenario.")}</p></div></header>
      <div className="two-col">
        <Card>
          <h3>📤 {t("Analyse a call")}</h3>
          <form onSubmit={submit} className="stack">
            <label>{t("Title")}<input required maxLength={120} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder={t("e.g. Discovery call with a distributor")} /></label>
            <div className="row gap wrap">
              <label>{t("Type of conversation")}<select value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}>
                {meta && Object.entries(meta.categories).map(([k, v]) => <option key={k} value={k}>{t(v)}</option>)}</select></label>
              <label>{t("Language")}<select value={f.language} onChange={(e) => setF({ ...f, language: e.target.value })}>
                {meta && Object.entries(meta.languages).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
            </div>
            <label>{t("Score against")}<select value={f.rubric_scenario_id} onChange={(e) => setF({ ...f, rubric_scenario_id: e.target.value })}>
              <option value="">{t("General rubric for this type of call")}</option>
              {scen.map((s) => <option key={s.id} value={s.id}>{t("Rubric of")}: {s.title}</option>)}</select></label>
            <label>{t("Recording or transcript file")}
              <input type="file" accept={`${AUDIO},${TEXT}`} onChange={(e) => { const fl = e.target.files?.[0] ?? null; setFile(fl); if (fl && /\.(txt|vtt|srt)$/i.test(fl.name)) detect(fl, ""); else setSpeakers([]); }} />
              <small className="muted">{t("Audio: MP3, WAV, M4A, OGG, WebM (up to 60 min). Transcript: TXT, VTT or SRT from Zoom, Teams, Meet, Gong…")}</small></label>
            {!file && <label>{t("…or paste the transcript")}<textarea rows={6} value={f.text} onChange={(e) => setF({ ...f, text: e.target.value })}
              onBlur={() => detect(null, f.text)} placeholder={"Rep: Hi, is this a good time?\nCustomer: I have five minutes."} /></label>}
            {speakers.length >= 2 && (
              <div><small>{t("Which speaker are you?")}</small>
                <div className="chips">{speakers.map((s) => (
                  <label key={s.label} className={`chip ${me === s.label ? "on" : ""}`} title={s.sample}>
                    <input type="radio" checked={me === s.label} onChange={() => setMe(s.label)} />{s.label}</label>))}
                  <label className={`chip ${me === "" ? "on" : ""}`}><input type="radio" checked={me === ""} onChange={() => setMe("")} />{t("Detect automatically")}</label></div></div>)}
            {isAudio && <p className="muted"><small>🎙 {t("The recording is transcribed and then discarded; only the transcript is kept.")}</small></p>}
            <label className="consent"><input type="checkbox" checked={f.consent} onChange={(e) => setF({ ...f, consent: e.target.checked })} />
              <span>{t("I may use this conversation for training, and the other participants were told it may be recorded. Phone numbers, emails, card, Aadhaar and PAN numbers are masked automatically.")}</span></label>
            {err && <div className="error">{err}</div>}
            <button className="primary" disabled={busy || !f.consent || (!file && !f.text.trim())}>{busy ? t("Uploading…") : t("Analyse call")}</button>
          </form>
        </Card>
        <Card>
          <div className="row"><h3 className="grow">🗂 {t("Analysed calls")}</h3>
            {isMgr && <div className="tabs small">{(["mine", "team"] as const).map((s) => <button key={s} className={scope === s ? "active" : ""} onClick={() => setScope(s)}>{t(s === "mine" ? "Mine" : "Team")}</button>)}</div>}</div>
          {!rows ? <Loading /> : rows.length === 0 ? <p className="muted">{t("No calls analysed yet.")}</p> : (
            <table className="table compact"><tbody>{rows.map((r) => (
              <tr key={r.id}>
                <td><Link to={`/calls/${r.id}`}><b>{r.title}</b></Link><br /><small className="muted">{scope === "team" && r.owner ? `${r.owner.name} · ` : ""}{new Date(r.created_at).toLocaleString()} · {r.source === "audio" ? "🎙" : "📝"}</small></td>
                <td>{r.status === "PROCESSING" ? <Badge tone="medium">{t("Analysing…")}</Badge> : r.status === "FAILED" ? <Badge tone="hard" >{t("Failed")}</Badge>
                  : <b style={{ color: scoreColor(r.overall_score) }}>{Math.round(r.overall_score ?? 0)}</b>}</td>
              </tr>))}</tbody></table>)}
        </Card>
      </div>
    </>
  );
}
