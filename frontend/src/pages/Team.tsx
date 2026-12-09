import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { Bar, Card, Loading, Stat, scoreColor } from "../components/ui";

interface TeamData {
  sessions: number; avg_score: number | null; practice_minutes: number; active_learners: number; total_learners: number;
  leaderboard: { user_id: string; name: string; role: string; sessions: number; avg_score: number | null; best_score: number | null; practice_minutes: number; last_active: string | null }[];
  scenarios: { scenario_id: string; title: string; attempts: number; avg_score: number | null }[];
  skill_gaps: Record<string, number>;
  recent_sessions: { id: string; learner: string; scenario: string; score: number | null; date: string }[];
}

export default function Team() {
  const [d, setD] = useState<TeamData | null>(null);
  useEffect(() => { api.get<TeamData>("/analytics/team").then(setD); }, []);
  if (!d) return <Loading />;
  const gaps = Object.entries(d.skill_gaps).sort((a, b) => a[1] - b[1]);
  return (
    <>
      <header className="page-head"><div><h1>Team Analytics</h1><p className="muted">Readiness, skill gaps and engagement across your team.</p></div></header>
      <div className="stats-row">
        <Stat label="Active learners" value={`${d.active_learners}/${d.total_learners}`} />
        <Stat label="Sessions" value={d.sessions} />
        <Stat label="Team avg score" value={d.avg_score} />
        <Stat label="Minutes practised" value={d.practice_minutes} />
      </div>
      <div className="two-col">
        <Card>
          <h3>🏆 Leaderboard</h3>
          <table className="table compact">
            <thead><tr><th>#</th><th>Name</th><th>Sessions</th><th>Avg</th><th>Best</th><th>Last active</th></tr></thead>
            <tbody>{d.leaderboard.map((r, i) => (
              <tr key={r.user_id}><td>{i + 1}</td><td>{r.name}</td><td>{r.sessions}</td>
                <td style={{ color: scoreColor(r.avg_score), fontWeight: 700 }}>{r.avg_score ?? "–"}</td><td>{r.best_score ?? "–"}</td>
                <td>{r.last_active ? new Date(r.last_active).toLocaleDateString() : "–"}</td></tr>))}</tbody>
          </table>
        </Card>
        <Card>
          <h3>Team skill gaps <small className="muted">(weakest first)</small></h3>
          {gaps.length ? gaps.map(([k, v]) => <Bar key={k} label={k} value={v} />) : <p className="muted">No completed sessions yet.</p>}
        </Card>
      </div>
      <div className="two-col">
        <Card>
          <h3>Scenario difficulty <small className="muted">(lowest avg first)</small></h3>
          {d.scenarios.map((s) => <Bar key={s.scenario_id} label={`${s.title} · ${s.attempts} attempts`} value={s.avg_score} max={100} suffix="" />)}
        </Card>
        <Card>
          <h3>Recent sessions</h3>
          <table className="table compact"><tbody>{d.recent_sessions.map((r) => (
            <tr key={r.id}><td>{r.learner}</td><td>{r.scenario}</td><td style={{ color: scoreColor(r.score), fontWeight: 700 }}>{r.score}</td>
              <td><Link to={`/report/${r.id}`}>Review →</Link></td></tr>))}</tbody></table>
        </Card>
      </div>
    </>
  );
}
