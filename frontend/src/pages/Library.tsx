import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, Scenario } from "../api";
import { useApp } from "../context";
import { Badge, Loading, scoreColor } from "../components/ui";

export default function Library() {
  const { meta } = useApp();
  const [items, setItems] = useState<Scenario[] | null>(null);
  const [cat, setCat] = useState("");
  const [diff, setDiff] = useState("");
  const [lang, setLang] = useState("");
  const [q, setQ] = useState("");

  useEffect(() => {
    const p = new URLSearchParams();
    if (cat) p.set("category", cat);
    if (diff) p.set("difficulty", diff);
    if (lang) p.set("language", lang);
    api.get<Scenario[]>(`/scenarios?${p}`).then(setItems);
  }, [cat, diff, lang]);

  const shown = useMemo(() => (items ?? []).filter((s) =>
    !q || `${s.title} ${s.description} ${s.tags} ${s.persona_role}`.toLowerCase().includes(q.toLowerCase())), [items, q]);

  return (
    <>
      <header className="page-head">
        <div><h1>Practice Library</h1><p className="muted">Pick a simulation, meet your AI persona, and practise out loud.</p></div>
      </header>
      <div className="filters">
        <input placeholder="Search scenarios…" value={q} onChange={(e) => setQ(e.target.value)} />
        <select value={cat} onChange={(e) => setCat(e.target.value)}>
          <option value="">All categories</option>
          {meta && Object.entries(meta.categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <select value={diff} onChange={(e) => setDiff(e.target.value)}>
          <option value="">Any difficulty</option><option value="easy">Easy</option><option value="medium">Medium</option><option value="hard">Hard</option>
        </select>
        <select value={lang} onChange={(e) => setLang(e.target.value)}>
          <option value="">Any language</option>
          {meta && Object.entries(meta.languages).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      {!items ? <Loading /> : (
        <div className="grid">
          {shown.map((s) => (
            <Link to={`/scenario/${s.id}`} key={s.id} className="scenario-card">
              <div className="sc-top">
                <Badge>{s.category_label}</Badge>
                <Badge tone={s.difficulty}>{s.difficulty}</Badge>
                <Badge tone="lang">{s.language_label}</Badge>
              </div>
              <h3>{s.title}</h3>
              <p className="muted clamp">{s.description}</p>
              <div className="persona-mini">
                <div className="avatar sm">{s.persona_name.charAt(0)}</div>
                <div><b>{s.persona_name}</b><small>{s.persona_role}</small></div>
              </div>
              <div className="sc-foot">
                <span>⏱ {s.duration_minutes} min</span>
                {s.stats?.attempts ? <span>Best <b style={{ color: scoreColor(s.stats.best_score) }}>{Math.round(s.stats.best_score ?? 0)}</b> · {s.stats.attempts} tries</span> : <span className="muted">Not attempted</span>}
              </div>
            </Link>
          ))}
          {!shown.length && <p className="muted">No scenarios match your filters.</p>}
        </div>
      )}
    </>
  );
}
