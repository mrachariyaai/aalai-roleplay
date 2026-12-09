import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, CompetencyStat, Technique } from "../api";
import { useApp } from "../context";
import { useT } from "../i18n";
import { Bar, Card, Delta, LevelBadge, Loading, Stat, TrendChart } from "../components/ui";

interface DevItem {
  competency: string; label: string; score: number | null; level: string; technique: Technique; drill: string;
  recommended: { id: string; title: string; difficulty: string }[];
}
interface Me {
  sessions: number; avg_score: number | null; best_score: number | null; practice_minutes: number;
  trend: { date: string; score: number | null; scenario: string }[]; skills: Record<string, number>;
  focus_areas: string[]; by_category: Record<string, number>;
  competencies?: Record<string, CompetencyStat>; current_score?: number | null; level?: string; development_plan?: DevItem[];
}

export default function Progress() {
  const { meta } = useApp();
  const t = useT();
  const [d, setD] = useState<Me | null>(null);
  useEffect(() => { api.get<Me>("/analytics/me").then(setD); }, []);
  if (!d) return <Loading />;
  const comps = Object.entries(d.competencies ?? {});
  return (
    <>
      <header className="page-head">
        <div><h1>{t("My Progress")}</h1><p className="muted">{t("Track your growth across skills and scenarios.")}</p></div>
        {d.level && d.sessions > 0 && <div className="center"><LevelBadge level={d.level} /><br /><small className="muted">{t("Based on your last 5 sessions")}</small></div>}
      </header>
      <div className="stats-row">
        <Stat label={t("Sessions completed")} value={d.sessions} />
        <Stat label={t("Current score")} value={d.current_score ?? d.avg_score} />
        <Stat label={t("Best score")} value={d.best_score} />
        <Stat label={t("Minutes practised")} value={d.practice_minutes} />
      </div>

      {(d.development_plan ?? []).length > 0 && (
        <section>
          <h2 className="section-title">🧭 {t("Your development plan")}</h2>
          <div className="plan-grid">
            {d.development_plan!.map((p, i) => (
              <Card key={p.competency} className="plan-card">
                <div className="plan-head"><span className="rank">{i + 1}</span>
                  <div className="grow"><h3>{p.label}</h3><small className="muted">{p.score != null ? `${Math.round(p.score)}/100 · ` : ""}{t(p.level)}</small></div></div>
                <div className="technique"><b>📘 {p.technique.name}</b><p>{p.technique.how}</p></div>
                <div className="drill"><b>🏋️ {t("Drill")}:</b> {p.drill}</div>
                <div className="row gap wrap plan-actions">
                  {p.recommended.map((r) => <Link key={r.id} className="button ghost small" to={`/scenario/${r.id}?focus=${p.competency}`}>▶ {r.title} · {t(r.difficulty)}</Link>)}
                </div>
              </Card>
            ))}
          </div>
        </section>
      )}

      <Card><h3>{t("Score trend")}</h3><TrendChart points={d.trend} /></Card>
      <div className="two-col">
        <Card>
          <h3>{t("Competency profile")}</h3>
          {comps.length ? comps.map(([k, c]) => (
            <div key={k} className="comp-row">
              <Bar label={`${t(c.label)} · ${t(c.level)}`} value={c.score} max={100} suffix="" />
              <Delta value={c.trend} />
            </div>
          )) : <p className="muted">{t("Complete a session to see your competency profile.")}</p>}
        </Card>
        <div className="stack">
          <Card>
            <h3>{t("Rubric skills")}</h3>
            {Object.keys(d.skills).length ? Object.entries(d.skills).map(([k, v]) => <Bar key={k} label={k} value={v} />) : <p className="muted">{t("No data yet.")}</p>}
          </Card>
          <Card><h3>{t("By category")}</h3>{Object.entries(d.by_category).map(([k, v]) => <Bar key={k} label={t(meta?.categories[k] ?? k)} value={v} max={100} suffix="" />)}</Card>
        </div>
      </div>
    </>
  );
}
