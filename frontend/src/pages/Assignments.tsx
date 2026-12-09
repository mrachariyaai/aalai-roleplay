import { FormEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, Scenario, User } from "../api";
import { useApp } from "../context";
import { useT } from "../i18n";
import { Badge, Card, Loading } from "../components/ui";

interface Asg { id: string; scenario_id: string; scenario_title: string; learner_name: string; assigned_by_name: string;
  due_date: string | null; min_score: number; status: string; note: string }

export default function Assignments() {
  const t = useT();
  const { user } = useApp();
  const isMgr = user?.role !== "learner";
  const [rows, setRows] = useState<Asg[] | null>(null);
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [people, setPeople] = useState<User[]>([]);
  const [f, setF] = useState({ scenario_id: "", learner_ids: [] as string[], due_date: "", min_score: 70, note: "" });
  const [msg, setMsg] = useState("");

  const load = () => api.get<Asg[]>("/assignments").then(setRows);
  useEffect(() => {
    load();
    if (isMgr) {
      api.get<Scenario[]>("/scenarios").then(setScenarios);
      api.get<User[]>("/auth/users").then((u) => setPeople(u.filter((x) => x.role === "learner")));
    }
  }, [isMgr]);

  const submit = async (e: FormEvent) => {
    e.preventDefault(); setMsg("");
    try {
      await api.post("/assignments", { ...f, due_date: f.due_date ? new Date(f.due_date).toISOString() : null });
      setMsg(t("Assigned ✓")); setF({ ...f, learner_ids: [], note: "" }); load();
    } catch (x) { setMsg((x as Error).message); }
  };
  const toggle = (id: string) => setF((s) => ({ ...s, learner_ids: s.learner_ids.includes(id) ? s.learner_ids.filter((x) => x !== id) : [...s.learner_ids, id] }));

  if (!rows) return <Loading />;
  return (
    <>
      <header className="page-head"><div><h1>{t("Assignments")}</h1><p className="muted">{isMgr ? t("Assign practice to your team with target scores.") : t("Practice assigned to you by your manager.")}</p></div></header>
      {isMgr && (
        <Card>
          <form className="assign-form" onSubmit={submit}>
            <label>{t("Scenario")}<select required value={f.scenario_id} onChange={(e) => setF({ ...f, scenario_id: e.target.value })}>
              <option value="">{t("Select…")}</option>{scenarios.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}</select></label>
            <label>{t("Due date")}<input type="date" value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} /></label>
            <label>{t("Pass score")}<input type="number" min={0} max={100} value={f.min_score} onChange={(e) => setF({ ...f, min_score: +e.target.value })} /></label>
            <label className="full">{t("Note")}<input value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} placeholder={t("e.g. Focus on discovery questions")} /></label>
            <div className="full"><small>{t("Learners")}</small><div className="row gap wrap">{people.map((p) =>
              <label key={p.id} className="chip"><input type="checkbox" checked={f.learner_ids.includes(p.id)} onChange={() => toggle(p.id)} />{p.name}</label>)}</div></div>
            <button className="primary" disabled={!f.scenario_id || !f.learner_ids.length}>{t("Assign")}</button>
            {msg && <span>{msg}</span>}
          </form>
        </Card>
      )}
      <table className="table">
        <thead><tr><th>{t("Scenario")}</th>{isMgr && <th>{t("Learner")}</th>}<th>{t("Due")}</th><th>{t("Target")}</th><th>{t("Status")}</th><th /></tr></thead>
        <tbody>
          {rows.map((a) => (
            <tr key={a.id}>
              <td>{a.scenario_title}{a.note && <><br /><small className="muted">{a.note}</small></>}</td>
              {isMgr && <td>{a.learner_name}</td>}
              <td>{a.due_date ? new Date(a.due_date).toLocaleDateString() : "–"}</td>
              <td>{a.min_score}</td>
              <td><Badge tone={a.status === "PASSED" ? "good" : a.status === "ATTEMPTED" ? "hard" : "medium"}>{t(a.status.toLowerCase().replace("_", " "))}</Badge></td>
              <td>{!isMgr && a.status !== "PASSED" && <Link to={`/scenario/${a.scenario_id}?assignment=${a.id}`}>{t("Start →")}</Link>}
                {isMgr && <button className="link" onClick={() => api.del(`/assignments/${a.id}`).then(load)}>{t("Remove")}</button>}</td>
            </tr>
          ))}
          {!rows.length && <tr><td colSpan={6} className="muted">{t("No assignments.")}</td></tr>}
        </tbody>
      </table>
    </>
  );
}
