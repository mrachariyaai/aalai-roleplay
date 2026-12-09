import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, CompetencyStat } from "../api";
import { useT } from "../i18n";
import { Bar, Card, Heatmap, Loading, Stat, scoreColor } from "../components/ui";

interface TeamData {
  sessions: number; avg_score: number | null; practice_minutes: number; active_learners: number; total_learners: number;
  leaderboard: { user_id: string; name: string; role: string; sessions: number; avg_score: number | null; best_score: number | null; practice_minutes: number; last_active: string | null }[];
  scenarios: { scenario_id: string; title: string; attempts: number; avg_score: number | null }[];
  skill_gaps: Record<string, number>;
  competency_gaps?: Record<string, CompetencyStat>;
  heatmap?: { user_id: string; name: string; competencies: Record<string, number | null> }[];
  recent_sessions: { id: string; learner: string; scenario: string; score: number | null; date: string }[];
}

export default function Team() {
  const t = useT();
  const [d, setD] = useState<TeamData | null>(null);
  useEffect(() => { api.get<TeamData>("/analytics/team").then(setD); }, []);
  if (!d) return <Loading />;
  const gaps = Object.entries(d.skill_gaps).sort((a, b) => a[1] - b[1]);
  const compGaps = Object.entries(d.competency_gaps ?? {});
  const columns = compGaps.map(([k, c]) => ({ key: k, label: t(c.label) }));
  return (
    <>
      <header className="page-head"><div><h1>{t("Team Analytics")}</h1><p className="muted">{t("Readiness, skill gaps and engagement across your team.")}</p></div></header>
      <div className="stats-row">
        <Stat label={t("Active learners")} value={`${d.active_learners}/${d.total_learners}`} />
        <Stat label={t("Sessions")} value={d.sessions} />
        <Stat label={t("Team avg score")} value={d.avg_score} />
        <Stat label={t("Minutes practised")} value={d.practice_minutes} />
      </div>
      <div className="two-col">
        <Card>
          <h3>🏆 {t("Leaderboard")}</h3>
          <table className="table compact">
            <thead><tr><th>#</th><th>{t("Name")}</th><th>{t("Sessions")}</th><th>{t("Avg")}</th><th>{t("Best")}</th><th>{t("Last active")}</th></tr></thead>
            <tbody>{d.leaderboard.map((r, i) => (
              <tr key={r.user_id}><td>{i + 1}</td><td>{r.name}</td><td>{r.sessions}</td>
                <td style={{ color: scoreColor(r.avg_score), fontWeight: 700 }}>{r.avg_score ?? "–"}</td><td>{r.best_score ?? "–"}</td>
                <td>{r.last_active ? new Date(r.last_active).toLocaleDateString() : "–"}</td></tr>))}</tbody>
          </table>
        </Card>
        <Card>
          <h3>{t("Team competency gaps")} <small className="muted">({t("weakest first")})</small></h3>
          {compGaps.length ? compGaps.map(([k, c]) => <Bar key={k} label={`${t(c.label)} · ${t(c.level)}`} value={c.score} max={100} suffix="" />)
            : gaps.length ? gaps.map(([k, v]) => <Bar key={k} label={k} value={v} />) : <p className="muted">{t("No completed sessions yet.")}</p>}
        </Card>
      </div>
      <Card>
        <h3>🗺️ {t("Skill heatmap")} <small className="muted">({t("learner × competency, last 5 sessions")})</small></h3>
        <Heatmap columns={columns} rows={(d.heatmap ?? []).map((h) => ({ id: h.user_id, name: h.name, values: h.competencies }))} />
        <div className="legend"><span><i style={{ background: "var(--good-bg)" }} />75+</span><span><i style={{ background: "var(--ok-bg)" }} />60–74</span>
          <span><i style={{ background: "var(--warn-bg)" }} />40–59</span><span><i style={{ background: "var(--bad-bg)" }} />&lt;40</span></div>
      </Card>
      <div className="two-col">
        <Card>
          <h3>{t("Scenario difficulty")} <small className="muted">({t("lowest avg first")})</small></h3>
          {d.scenarios.map((s) => <Bar key={s.scenario_id} label={`${s.title} · ${t("{n} attempts", { n: s.attempts })}`} value={s.avg_score} max={100} suffix="" />)}
        </Card>
        <Card>
          <h3>{t("Recent sessions")}</h3>
          <table className="table compact"><tbody>{d.recent_sessions.map((r) => (
            <tr key={r.id}><td>{r.learner}</td><td>{r.scenario}</td><td style={{ color: scoreColor(r.score), fontWeight: 700 }}>{r.score}</td>
              <td><Link to={`/report/${r.id}`}>{t("Review")} →</Link></td></tr>))}</tbody></table>
        </Card>
      </div>
    </>
  );
}
