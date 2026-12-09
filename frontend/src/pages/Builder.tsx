import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, Framework, RubricItem, Scenario } from "../api";
import { speak } from "../audio";
import { useApp } from "../context";
import { useT } from "../i18n";
import { Badge, Card } from "../components/ui";
import PersonaAvatar from "../components/PersonaAvatar";
import { RulesEditor } from "../components/Compliance";
import { Persona } from "./Personas";

type Draft = Omit<Scenario, "id" | "category_label" | "language_label" | "stats"> & { id?: string };

const EMPTY: Draft = {
  title: "", category: "sales", difficulty: "medium", language: "en-IN", description: "", learner_role: "", learner_objective: "",
  persona_name: "", persona_role: "", persona_personality: "", persona_background: "", persona_hidden_goals: "", opening_line: "",
  voice_speaker: "priya", voice_pace: 1, rubric: [{ name: "Communication", description: "Clarity, empathy and structure", weight: 1 }],
  max_turns: 20, duration_minutes: 10, tags: "", is_published: true, persona_id: null, curveballs: [], compliance: null,
};

export default function Builder() {
  const t = useT();
  const { id } = useParams();
  const nav = useNavigate();
  const { meta } = useApp();
  const [list, setList] = useState<Scenario[]>([]);
  const [d, setD] = useState<Draft>(EMPTY);
  const [brief, setBrief] = useState("");
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState("");
  const [fw, setFw] = useState<Framework | null>(null);
  const [personas, setPersonas] = useState<Persona[]>([]);
  const [newBall, setNewBall] = useState("");

  const loadList = () => api.get<Scenario[]>("/scenarios?include_drafts=true").then(setList);
  useEffect(() => { loadList(); api.get<Framework>("/analytics/framework?lang=en-IN").then(setFw).catch(() => {}); api.get<Persona[]>("/personas").then(setPersonas).catch(() => {}); }, []);
  useEffect(() => {
    if (id) api.get<Scenario>(`/scenarios/${id}`).then((s) => setD(s));
    else setD(EMPTY);
  }, [id]);

  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setD((x) => ({ ...x, [k]: v }));
  const pickPersona = (pid: string) => {
    const p = personas.find((x) => x.id === pid);
    if (!p) { set("persona_id", null); return; }
    setD((x) => ({ ...x, persona_id: p.id, persona_name: p.name, persona_role: p.role, persona_personality: p.personality,
      persona_background: p.background, persona_hidden_goals: p.hidden_goals, voice_speaker: p.voice_speaker, voice_pace: p.voice_pace }));
  };
  const linked = personas.find((x) => x.id === d.persona_id);
  const setRubric = (i: number, patch: Partial<RubricItem>) => set("rubric", d.rubric.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  const generate = async () => {
    setBusy("generate"); setMsg("");
    try {
      const g = await api.post<Partial<Draft>>("/scenarios/generate", { brief, language: d.language, difficulty: d.difficulty, category: d.category });
      setD({ ...EMPTY, ...g, id: d.id, voice_speaker: g.voice_speaker || d.voice_speaker, is_published: false });
      setMsg(t("Draft generated — review, tweak and save."));
    } catch (e) { setMsg((e as Error).message); } finally { setBusy(""); }
  };

  const save = async () => {
    setBusy("save"); setMsg("");
    try {
      const body = { ...d };
      const s = d.id ? await api.put<Scenario>(`/scenarios/${d.id}`, body) : await api.post<Scenario>("/scenarios", body);
      setMsg(t("Saved ✓")); loadList(); nav(`/builder/${s.id}`);
    } catch (e) { setMsg((e as Error).message); } finally { setBusy(""); }
  };

  const preview = async () => {
    setBusy("voice");
    try {
      const text = d.opening_line || "Hello, this is a voice preview.";
      const r = await api.post<{ audios: string[] }>("/scenarios/voice-preview", { text, language: d.language, speaker: d.voice_speaker, pace: d.voice_pace });
      await speak(r.audios, text, d.language);
    } finally { setBusy(""); }
  };

  const archive = async () => {
    if (!d.id || !confirm(t("Unpublish this scenario?"))) return;
    await api.del(`/scenarios/${d.id}`); loadList(); set("is_published", false);
  };

  const input = (k: keyof Draft, label: string, textarea = false) => (
    <label className={textarea ? "full" : ""}>{label}
      {textarea ? <textarea rows={2} value={String(d[k] ?? "")} onChange={(e) => set(k, e.target.value as never)} />
        : <input value={String(d[k] ?? "")} onChange={(e) => set(k, e.target.value as never)} />}
    </label>
  );

  return (
    <div className="builder">
      <aside className="builder-list">
        <button className="primary" onClick={() => nav("/builder")}>+ {t("New scenario")}</button>
        {list.map((s) => (
          <button key={s.id} className={`list-item ${s.id === d.id ? "active" : ""}`} onClick={() => nav(`/builder/${s.id}`)}>
            <b>{s.title}</b><small>{s.category_label} · {s.language_label} {!s.is_published && <Badge>{t("draft")}</Badge>}</small>
          </button>
        ))}
      </aside>
      <section className="builder-main">
        <header className="page-head"><div><h1>{d.id ? t("Edit scenario") : t("New scenario")}</h1><p className="muted">{t("Design the persona, objective and scoring rubric.")}</p></div></header>
        <Card className="ai-gen">
          <h3>✨ {t("Generate with AI")}</h3>
          <p className="muted">{t("Describe the situation in one or two sentences — we'll draft the persona, hidden objections, opening line and rubric.")}</p>
          <div className="row gap">
            <input className="grow" placeholder={t("e.g. A pharmacist handling a customer asking for antibiotics without prescription")} value={brief} onChange={(e) => setBrief(e.target.value)} />
            <button className="primary" disabled={brief.length < 5 || !!busy} onClick={generate}>{busy === "generate" ? t("Generating…") : t("Generate")}</button>
          </div>
        </Card>
        <Card>
          <div className="form-grid">
            {input("title", "Title")}
            <label>{t("Category")}<select value={d.category} onChange={(e) => set("category", e.target.value)}>
              {meta && Object.entries(meta.categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
            <label>{t("Difficulty")}<select value={d.difficulty} onChange={(e) => set("difficulty", e.target.value as Draft["difficulty"])}>
              <option value="easy">{t("Easy")}</option><option value="medium">{t("Medium")}</option><option value="hard">{t("Hard")}</option></select></label>
            <label>{t("Language")}<select value={d.language} onChange={(e) => set("language", e.target.value)}>
              {meta && Object.entries(meta.languages).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
            {input("description", "Situation / context", true)}
            {input("learner_role", "Learner plays")}
            {input("learner_objective", "Learner objective (success criteria)", true)}
          </div>
          <h3>{t("Persona")}</h3>
          <div className="persona-pick">
            <PersonaAvatar personaId={linked?.avatar_moods.length ? linked.id : null} name={d.persona_name || "?"} size="lg" version={linked?.avatar_version} />
            <label>{t("Start from library persona")}<select value={d.persona_id || ""} onChange={(e) => pickPersona(e.target.value)}>
              <option value="">{t("— Custom persona (no avatar) —")}</option>
              {personas.map((p) => <option key={p.id} value={p.id}>{p.name} · {p.archetype || p.role}</option>)}</select>
              <small className="muted">{t("Copies the persona's details here (you can still edit them) and uses its avatar and curveballs.")}</small></label>
          </div>
          <div className="form-grid">
            {input("persona_name", "Name")}
            {input("persona_role", "Role")}
            {input("persona_personality", "Personality & communication style", true)}
            {input("persona_background", "Background", true)}
            {input("persona_hidden_goals", "Hidden goals / objections (revealed only if probed well)", true)}
            {input("opening_line", "Opening line (in scenario language)", true)}
            <label>Voice (Sarvam)<select value={d.voice_speaker} onChange={(e) => set("voice_speaker", e.target.value)}>
              {meta && Object.entries(meta.speakers).map(([k, g]) => <option key={k} value={k}>{k} ({g})</option>)}</select></label>
            <label>{t("Voice pace")}<input type="number" step="0.1" min={0.5} max={2} value={d.voice_pace} onChange={(e) => set("voice_pace", +e.target.value)} /></label>
            <label>&nbsp;<button type="button" className="ghost" onClick={preview} disabled={!!busy}>{busy === "voice" ? t("Playing…") : `🔊 ${t("Preview voice")}`}</button></label>
            <label>{t("Max turns")}<input type="number" min={2} max={60} value={d.max_turns} onChange={(e) => set("max_turns", +e.target.value)} /></label>
            <label>Duration (min)<input type="number" min={1} max={60} value={d.duration_minutes} onChange={(e) => set("duration_minutes", +e.target.value)} /></label>
            {input("tags", "Tags (comma separated)")}
          </div>
          <h3>⚖️ {t("Compliance rules")}</h3>
          <p className="muted"><small>{t("For regulated conversations (collections, insurance, pharma…): what the learner must say and must never say. A broken critical rule fails the attempt automatically and flags it to the manager.")}</small></p>
          <RulesEditor value={d.compliance} onChange={(v) => set("compliance", v)} />
          <h3>{t("Curveballs")}</h3>
          <p className="muted"><small>{t("One is picked at random for each attempt (plus the linked persona's own), so repeat attempts play out differently. The learner sees which one it was after the call.")}</small></p>
          <ul className="curveballs">
            {d.curveballs.map((c, i) => <li key={i}><span>{c}</span><button type="button" className="ghost small" onClick={() => set("curveballs", d.curveballs.filter((_, j) => j !== i))}>✕</button></li>)}
            {linked?.curveballs.map((c, i) => <li key={`p${i}`} className="muted"><span>{c}</span><small>{t("from persona")}</small></li>)}
          </ul>
          <div className="row">
            <input value={newBall} placeholder={t("e.g. Mid-call, mentions a competitor quoted 20% less")} onChange={(e) => setNewBall(e.target.value)} />
            <button type="button" className="ghost" disabled={!newBall.trim()} onClick={() => { set("curveballs", [...d.curveballs, newBall.trim()]); setNewBall(""); }}>{t("Add")}</button>
          </div>
          <h3>{t("Scoring rubric")}</h3>
          <p className="muted"><small>{t("Each criterion maps to a competency so learners get a targeted improvement plan. Rubric = 60% of the score, delivery 25%, outcome 15%.")}</small></p>
          {d.rubric.map((r, i) => (
            <div key={i} className="rubric-row">
              <input placeholder={t("Criterion")} value={r.name} onChange={(e) => setRubric(i, { name: e.target.value })} />
              <input className="grow" placeholder={t("What good looks like")} value={r.description} onChange={(e) => setRubric(i, { description: e.target.value })} />
              <select className="comp-select" value={r.competency ?? ""} onChange={(e) => setRubric(i, { competency: e.target.value || null })} title={t("Competency (drives the improvement plan)")}>
                <option value="">{t("Auto-detect skill")}</option>
                {fw && Object.entries(fw.competencies).map(([k, c]) => <option key={k} value={k}>{c.label}</option>)}
              </select>
              <input type="number" min={0.1} max={10} step={0.5} value={r.weight} onChange={(e) => setRubric(i, { weight: +e.target.value })} title={t("Weight")} />
              <button className="link" onClick={() => set("rubric", d.rubric.filter((_, j) => j !== i))}>✕</button>
            </div>
          ))}
          <button className="ghost" onClick={() => set("rubric", [...d.rubric, { name: "", description: "", weight: 1 }])}>+ {t("Add criterion")}</button>
          <div className="row gap save-row">
            <label className="chip"><input type="checkbox" checked={d.is_published} onChange={(e) => set("is_published", e.target.checked)} /> {t("Published")}</label>
            <button className="primary" onClick={save} disabled={!!busy || !d.title || !d.persona_name || !d.persona_role}>{busy === "save" ? t("Saving…") : t("Save scenario")}</button>
            {d.id && <button className="ghost" onClick={() => nav(`/scenario/${d.id}`)}>{t("Test it ▶")}</button>}
            {d.id && d.is_published && <button className="danger" onClick={archive}>{t("Unpublish")}</button>}
            {msg && <span>{msg}</span>}
          </div>
        </Card>
      </section>
    </div>
  );
}
