import { useEffect, useState } from "react";
import { api } from "../api";
import { useApp } from "../context";
import { Bar, Card, Loading, Stat, TrendChart } from "../components/ui";

interface Me {
  sessions: number; avg_score: number | null; best_score: number | null; practice_minutes: number;
  trend: { date: string; score: number | null; scenario: string }[]; skills: Record<string, number>;
  focus_areas: string[]; by_category: Record<string, number>;
}

export default function Progress() {
  const { meta } = useApp();
  const [d, setD] = useState<Me | null>(null);
  useEffect(() => { api.get<Me>("/analytics/me").then(setD); }, []);
  if (!d) return <Loading />;
  return (
    <>
      <header className="page-head"><div><h1>My Progress</h1><p className="muted">Track your growth across skills and scenarios.</p></div></header>
      <div className="stats-row">
        <Stat label="Sessions completed" value={d.sessions} />
        <Stat label="Average score" value={d.avg_score} />
        <Stat label="Best score" value={d.best_score} />
        <Stat label="Minutes practised" value={d.practice_minutes} />
      </div>
      <Card><h3>Score trend</h3><TrendChart points={d.trend} /></Card>
      <div className="two-col">
        <Card>
          <h3>Skills</h3>
          {Object.keys(d.skills).length ? Object.entries(d.skills).map(([k, v]) => <Bar key={k} label={k} value={v} />) : <p className="muted">No data yet.</p>}
        </Card>
        <div className="stack">
          <Card><h3>🎯 Focus areas</h3>{d.focus_areas.length ? <ol>{d.focus_areas.map((f) => <li key={f}>{f}</li>)}</ol> : <p className="muted">Complete a session to get recommendations.</p>}</Card>
          <Card><h3>By category</h3>{Object.entries(d.by_category).map(([k, v]) => <Bar key={k} label={meta?.categories[k] ?? k} value={v} max={100} suffix="" />)}</Card>
        </div>
      </div>
    </>
  );
}
