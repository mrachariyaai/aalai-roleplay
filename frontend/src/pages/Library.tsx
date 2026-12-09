import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, Scenario } from "../api";
import { useApp } from "../context";
import { useT } from "../i18n";
import { Badge, Loading, scoreColor } from "../components/ui";
import PersonaAvatar from "../components/PersonaAvatar";
import { Engagement, getEngagement } from "../engagement";

export default function Library() {
  const t = useT();
  const { meta } = useApp();
  const [items, setItems] = useState<Scenario[] | null>(null);
  const [cat, setCat] = useState("");
  const [diff, setDiff] = useState("");
  const [lang, setLang] = useState("");
  const [q, setQ] = useState("");
  const [eng, setEng] = useState<Engagement | null>(null);
  useEffect(() => { getEngagement().then(setEng).catch(() => {}); }, []);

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
        <div><h1>{t("Practice Library")}</h1><p className="muted">{t("Pick a simulation, meet your AI persona, and practise out loud.")}</p></div>
        {eng && <Link to="/engagement" className="streak-chip" title={t("Goals & badges")}>
          <span className={eng.streak ? "lit" : ""}>🔥 {eng.streak}</span>
          <span>📅 {eng.week_sessions}/{eng.goal}</span>
          <span>⭐ {t("Lv")} {eng.level.level}</span>
        </Link>}
      </header>
      <div className="filters">
        <input placeholder={t("Search scenarios…")} value={q} onChange={(e) => setQ(e.target.value)} />
        <select value={cat} onChange={(e) => setCat(e.target.value)}>
          <option value="">{t("All categories")}</option>
          {meta && Object.entries(meta.categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <select value={diff} onChange={(e) => setDiff(e.target.value)}>
          <option value="">{t("Any difficulty")}</option><option value="easy">{t("Easy")}</option><option value="medium">{t("Medium")}</option><option value="hard">{t("Hard")}</option>
        </select>
        <select value={lang} onChange={(e) => setLang(e.target.value)}>
          <option value="">{t("Any language")}</option>
          {meta && Object.entries(meta.languages).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      {!items ? <Loading /> : (
        <div className="grid">
          {shown.map((s) => (
            <Link to={`/scenario/${s.id}`} key={s.id} className="scenario-card">
              <div className="sc-top">
                <Badge>{t(s.category_label)}</Badge>
                <Badge tone={s.difficulty}>{t(s.difficulty)}</Badge>
                <Badge tone="lang">{s.language_label}</Badge>
                {s.compliance && <Badge tone="hard">⚖️ {t("Compliance")}</Badge>}
              </div>
              <h3>{s.title}</h3>
              <p className="muted clamp">{s.description}</p>
              <div className="persona-mini">
                <PersonaAvatar personaId={s.avatar_version != null ? s.persona_id : null} name={s.persona_name} size="sm" version={s.avatar_version ?? undefined} />
                <div><b>{s.persona_name}</b><small>{s.persona_role}</small></div>
              </div>
              <div className="sc-foot">
                <span>⏱ {t("{n} min", { n: s.duration_minutes })}</span>
                {s.stats?.attempts ? <span>{t("Best")} <b style={{ color: scoreColor(s.stats.best_score) }}>{Math.round(s.stats.best_score ?? 0)}</b> · {t("{n} tries", { n: s.stats.attempts })}</span> : <span className="muted">{t("Not attempted")}</span>}
              </div>
            </Link>
          ))}
          {!shown.length && <p className="muted">{t("No scenarios match your filters.")}</p>}
        </div>
      )}
    </>
  );
}
