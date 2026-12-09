import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, RubricItem, Scenario } from "../api";
import { speak } from "../audio";
import { useApp } from "../context";
import { Badge, Card } from "../components/ui";

type Draft = Omit<Scenario, "id" | "category_label" | "language_label" | "stats"> & { id?: string };

const EMPTY: Draft = {
  title: "", category: "sales", difficulty: "medium", language: "en-IN", description: "", learner_role: "", learner_objective: "",
  persona_name: "", persona_role: "", persona_personality: "", persona_background: "", persona_hidden_goals: "", opening_line: "",
  voice_speaker: "anushka", voice_pace: 1, rubric: [{ name: "Communication", description: "Clarity, empathy and structure", weight: 1 }],
  max_turns: 20, duration_minutes: 10, tags: "", is_published: true,
};

export default function Builder() {
  const { id } = useParams();
  const nav = useNavigate();
  const { meta } = useApp();
  const [list, setList] = useState<Scenario[]>([]);
  const [d, setD] = useState<Draft>(EMPTY);
  const [brief, setBrief] = useState("");
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState("");

  const loadList = () => api.get<Scenario[]>("/scenarios?include_drafts=true").then(setList);
  useEffect(() => { loadList(); }, []);
  useEffect(() => {
    if (id) api.get<Scenario>(`/scenarios/${id}`).then((s) => setD(s));
    else setD(EMPTY);
  }, [id]);

  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setD((x) => ({ ...x, [k]: v }));
  const setRubric = (i: number, patch: Partial<RubricItem>) => set("rubric", d.rubric.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  const generate = async () => {
    setBusy("generate"); setMsg("");
    try {
      const g = await api.post<Partial<Draft>>("/scenarios/generate", { brief, language: d.language, difficulty: d.difficulty, category: d.category });
      setD({ ...EMPTY, ...g, id: d.id, voice_speaker: g.voice_speaker || d.voice_speaker, is_published: false });
      setMsg("Draft generated — review, tweak and save.");
    } catch (e) { setMsg((e as Error).message); } finally { setBusy(""); }
  };

  const save = async () => {
    setBusy("save"); setMsg("");
    try {
      const body = { ...d };
      const s = d.id ? await api.put<Scenario>(`/scenarios/${d.id}`, body) : await api.post<Scenario>("/scenarios", body);
      setMsg("Saved ✓"); loadList(); nav(`/builder/${s.id}`);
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
    if (!d.id || !confirm("Unpublish this scenario?")) return;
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
        <button className="primary" onClick={() => nav("/builder")}>+ New scenario</button>
        {list.map((s) => (
          <button key={s.id} className={`list-item ${s.id === d.id ? "active" : ""}`} onClick={() => nav(`/builder/${s.id}`)}>
            <b>{s.title}</b><small>{s.category_label} · {s.language_label} {!s.is_published && <Badge>draft</Badge>}</small>
          </button>
        ))}
      </aside>
      <section className="builder-main">
        <header className="page-head"><div><h1>{d.id ? "Edit scenario" : "New scenario"}</h1><p className="muted">Design the persona, objective and scoring rubric.</p></div></header>
        <Card className="ai-gen">
          <h3>✨ Generate with AI</h3>
          <p className="muted">Describe the situation in one or two sentences — we'll draft the persona, hidden objections, opening line and rubric.</p>
          <div className="row gap">
            <input className="grow" placeholder="e.g. A pharmacist handling a customer asking for antibiotics without prescription" value={brief} onChange={(e) => setBrief(e.target.value)} />
            <button className="primary" disabled={brief.length < 5 || !!busy} onClick={generate}>{busy === "generate" ? "Generating…" : "Generate"}</button>
          </div>
        </Card>
        <Card>
          <div className="form-grid">
            {input("title", "Title")}
            <label>Category<select value={d.category} onChange={(e) => set("category", e.target.value)}>
              {meta && Object.entries(meta.categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
            <label>Difficulty<select value={d.difficulty} onChange={(e) => set("difficulty", e.target.value as Draft["difficulty"])}>
              <option value="easy">Easy</option><option value="medium">Medium</option><option value="hard">Hard</option></select></label>
            <label>Language<select value={d.language} onChange={(e) => set("language", e.target.value)}>
              {meta && Object.entries(meta.languages).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
            {input("description", "Situation / context", true)}
            {input("learner_role", "Learner plays")}
            {input("learner_objective", "Learner objective (success criteria)", true)}
          </div>
          <h3>Persona</h3>
          <div className="form-grid">
            {input("persona_name", "Name")}
            {input("persona_role", "Role")}
            {input("persona_personality", "Personality & communication style", true)}
            {input("persona_background", "Background", true)}
            {input("persona_hidden_goals", "Hidden goals / objections (revealed only if probed well)", true)}
            {input("opening_line", "Opening line (in scenario language)", true)}
            <label>Voice (Sarvam)<select value={d.voice_speaker} onChange={(e) => set("voice_speaker", e.target.value)}>
              {meta && Object.entries(meta.speakers).map(([k, g]) => <option key={k} value={k}>{k} ({g})</option>)}</select></label>
            <label>Voice pace<input type="number" step="0.1" min={0.5} max={2} value={d.voice_pace} onChange={(e) => set("voice_pace", +e.target.value)} /></label>
            <label>&nbsp;<button type="button" className="ghost" onClick={preview} disabled={!!busy}>{busy === "voice" ? "Playing…" : "🔊 Preview voice"}</button></label>
            <label>Max turns<input type="number" min={2} max={60} value={d.max_turns} onChange={(e) => set("max_turns", +e.target.value)} /></label>
            <label>Duration (min)<input type="number" min={1} max={60} value={d.duration_minutes} onChange={(e) => set("duration_minutes", +e.target.value)} /></label>
            {input("tags", "Tags (comma separated)")}
          </div>
          <h3>Scoring rubric</h3>
          {d.rubric.map((r, i) => (
            <div key={i} className="rubric-row">
              <input placeholder="Criterion" value={r.name} onChange={(e) => setRubric(i, { name: e.target.value })} />
              <input className="grow" placeholder="What good looks like" value={r.description} onChange={(e) => setRubric(i, { description: e.target.value })} />
              <input type="number" min={0.1} max={10} step={0.5} value={r.weight} onChange={(e) => setRubric(i, { weight: +e.target.value })} title="Weight" />
              <button className="link" onClick={() => set("rubric", d.rubric.filter((_, j) => j !== i))}>✕</button>
            </div>
          ))}
          <button className="ghost" onClick={() => set("rubric", [...d.rubric, { name: "", description: "", weight: 1 }])}>+ Add criterion</button>
          <div className="row gap save-row">
            <label className="chip"><input type="checkbox" checked={d.is_published} onChange={(e) => set("is_published", e.target.checked)} /> Published</label>
            <button className="primary" onClick={save} disabled={!!busy || !d.title || !d.persona_name || !d.persona_role}>{busy === "save" ? "Saving…" : "Save scenario"}</button>
            {d.id && <button className="ghost" onClick={() => nav(`/scenario/${d.id}`)}>Test it ▶</button>}
            {d.id && d.is_published && <button className="danger" onClick={archive}>Unpublish</button>}
            {msg && <span>{msg}</span>}
          </div>
        </Card>
      </section>
    </div>
  );
}
