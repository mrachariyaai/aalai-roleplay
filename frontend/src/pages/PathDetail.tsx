import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, User } from "../api";
import { useApp } from "../context";
import { useT } from "../i18n";
import { LearningPath } from "../paths";
import { Badge, Card, Loading, scoreColor } from "../components/ui";

interface TeamRow { learner: { id: string; name: string; team: string }; status: string; due_date: string | null; overdue: boolean;
  passed: number; total: number; percent: number; average_score: number | null; steps: { state: string; best_score: number | null }[] }

export default function PathDetail() {
  const { id } = useParams();
  const t = useT();
  const { user } = useApp();
  const isMgr = user?.role !== "learner";
  const [p, setP] = useState<LearningPath | null>(null);
  const [team, setTeam] = useState<TeamRow[]>([]);
  const [people, setPeople] = useState<User[]>([]);
  const [pick, setPick] = useState<string[]>([]);
  const [due, setDue] = useState("");
  const [msg, setMsg] = useState("");
  const load = () => {
    api.get<LearningPath>(`/paths/${id}`).then(setP);
    if (isMgr) api.get<TeamRow[]>(`/paths/${id}/progress`).then(setTeam).catch(() => {});
  };
  useEffect(() => { load(); if (isMgr) api.get<User[]>("/auth/users").then((u) => setPeople(u.filter((x) => x.role === "learner"))); }, [id]);
  if (!p) return <Loading />;
  const enroll = async () => { await api.post(`/paths/${id}/enroll`); load(); };
  const assign = async () => {
    setMsg("");
    try {
      const r = await api.post<{ assigned: number }>(`/paths/${id}/assign`, { learner_ids: pick, due_date: due ? new Date(due).toISOString() : null });
      setMsg(t("Assigned to {n} learners ✓", { n: r.assigned })); setPick([]); load();
    } catch (x) { setMsg((x as Error).message); }
  };
  const archive = async () => { if (confirm(t("Unpublish this path? Progress and certificates are kept."))) { await api.del(`/paths/${id}`); load(); } };
  const pr = p.progress;
  return (
    <>
      <header className="page-head">
        <div>
          <small className="muted"><Link to="/paths">← {t("Learning paths")}</Link></small>
          <h1>🧭 {p.title}</h1>
          <p className="muted">{p.description}</p>
          <div className="row gap wrap">
            <Badge tone="lang">{t("{n} steps", { n: p.step_count })} · ⏱ {t("{n} min", { n: p.minutes })}</Badge>
            <Badge>{t("pass mark {n}", { n: p.pass_mark })}</Badge>
            {p.team && <Badge>{p.team}</Badge>}
            {!p.is_published && <Badge tone="medium">{t("Draft")}</Badge>}
          </div>
        </div>
        <div className="row gap">
          {p.can_edit && <Link className="button ghost" to={`/paths/${p.id}/edit`}>✎ {t("Edit")}</Link>}
          {p.can_edit && p.is_published && <button className="ghost" onClick={archive}>{t("Unpublish")}</button>}
          {!p.enrollment && p.is_published && <button className="primary" onClick={enroll}>{t("Start this path")}</button>}
        </div>
      </header>

      {p.enrollment && (
        <Card className={pr.completed ? "path-done" : ""}>
          <div className="row gap wrap">
            <div className="grow">
              <h3>{pr.completed ? `🏆 ${t("Path completed!")}` : t("Your progress")}</h3>
              <div className="progress-bar big"><span style={{ width: `${pr.percent}%` }} /></div>
              <small className="muted">{t("{a} of {b} passed", { a: pr.passed, b: pr.total })}
                {pr.average_score != null && <> · {t("average score {n}", { n: Math.round(pr.average_score) })}</>}
                {p.enrollment.due_date && !pr.completed && <> · {t("Due")} {new Date(p.enrollment.due_date).toLocaleDateString()}</>}</small>
            </div>
            {pr.completed ? <Link className="button primary" to="/certificates">🎓 {t("View certificate")}</Link>
              : pr.next && <Link className="button primary" to={`/scenario/${pr.next.scenario_id}`}>▶ {t("Continue: {title}", { title: pr.next.title })}</Link>}
          </div>
        </Card>
      )}

      <ol className="path-steps">
        {pr.steps.map((s, i) => (
          <li key={s.step_id} className={`path-step ${s.state}`}>
            <span className="step-num">{s.state === "passed" ? "✓" : s.state === "locked" ? "🔒" : i + 1}</span>
            <div className="grow">
              <b>{s.title}</b>
              <small className="muted"> · {t(s.difficulty)} · {t("pass mark {n}", { n: s.min_score })}{s.duration_minutes ? ` · ⏱ ${t("{n} min", { n: s.duration_minutes })}` : ""}</small>
              {s.best_score != null && <div><small>{t("Best")} <b style={{ color: scoreColor(s.best_score) }}>{Math.round(s.best_score)}</b> · {t("{n} tries", { n: s.attempts })}
                {s.session_id && <> · <Link to={`/report/${s.session_id}`}>{t("report")}</Link></>}</small></div>}
            </div>
            {s.state !== "locked" && <Link className={`button small ${s.state === "current" ? "primary" : "ghost"}`} to={`/scenario/${s.scenario_id}`}>
              {s.state === "current" ? t("Start") : t("Practise again")}</Link>}
          </li>))}
      </ol>

      {isMgr && (
        <div className="two-col">
          <Card>
            <h3>👥 {t("Team progress")}</h3>
            {team.length === 0 ? <p className="muted">{t("Nobody has started this path yet.")}</p> : (
              <table className="table compact"><thead><tr><th>{t("Learner")}</th><th>{t("Steps")}</th><th>{t("Progress")}</th><th>{t("Avg")}</th></tr></thead>
                <tbody>{team.map((r) => (
                  <tr key={r.learner.id}><td>{r.learner.name}{r.overdue && <> <Badge tone="hard">{t("Overdue")}</Badge></>}</td>
                    <td><div className="path-dots">{r.steps.map((s, i) => <span key={i} className={`pdot ${s.state}`} title={s.best_score != null ? String(Math.round(s.best_score)) : ""} />)}</div></td>
                    <td>{r.status === "COMPLETED" ? <Badge tone="good">🏆 {t("Completed")}</Badge> : `${r.percent}%`}</td>
                    <td>{r.average_score != null ? Math.round(r.average_score) : "—"}</td></tr>))}</tbody></table>)}
          </Card>
          {p.is_published && (
            <Card>
              <h3>📌 {t("Assign to learners")}</h3>
              <div className="chips">{people.map((u) => (
                <label key={u.id} className={`chip ${pick.includes(u.id) ? "on" : ""}`}>
                  <input type="checkbox" checked={pick.includes(u.id)} onChange={() => setPick(pick.includes(u.id) ? pick.filter((x) => x !== u.id) : [...pick, u.id])} />{u.name}</label>))}</div>
              <label>{t("Due date (optional)")}<input type="date" value={due} onChange={(e) => setDue(e.target.value)} /></label>
              <button className="primary" disabled={!pick.length} onClick={assign} style={{ marginTop: ".6rem" }}>{t("Assign")}</button>
              {msg && <p className="muted">{msg}</p>}
            </Card>)}
        </div>
      )}
    </>
  );
}
