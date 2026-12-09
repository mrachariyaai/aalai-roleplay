import { FormEvent, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, Scenario } from "../api";
import { useApp } from "../context";
import { useT } from "../i18n";
import { LearningPath } from "../paths";
import { Badge, Card, Loading } from "../components/ui";

interface StepF { scenario_id: string; min_score: string }

export default function PathBuilder() {
  const { id } = useParams();
  const t = useT();
  const nav = useNavigate();
  const { user } = useApp();
  const [scen, setScen] = useState<Scenario[] | null>(null);
  const [f, setF] = useState({ title: "", description: "", team: "", pass_mark: 70, is_published: true });
  const [steps, setSteps] = useState<StepF[]>([]);
  const [add, setAdd] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => {
    api.get<Scenario[]>("/scenarios").then(setScen);
    if (id) api.get<LearningPath>(`/paths/${id}`).then((p) => {
      setF({ title: p.title, description: p.description, team: p.team ?? "", pass_mark: p.pass_mark, is_published: p.is_published });
      setSteps(p.progress.steps.map((s) => ({ scenario_id: s.scenario_id, min_score: s.min_score === p.pass_mark ? "" : String(s.min_score) })));
    });
  }, [id]);
  if (!scen) return <Loading />;
  const byId = Object.fromEntries(scen.map((s) => [s.id, s]));
  const move = (i: number, d: number) => {
    const s = [...steps]; const [x] = s.splice(i, 1); s.splice(i + d, 0, x); setSteps(s);
  };
  const save = async (e: FormEvent) => {
    e.preventDefault(); setErr("");
    try {
      const body = { ...f, team: f.team || null, steps: steps.map((s) => ({ scenario_id: s.scenario_id, min_score: s.min_score === "" ? null : +s.min_score })) };
      const p = id ? await api.put<LearningPath>(`/paths/${id}`, body) : await api.post<LearningPath>("/paths", body);
      nav(`/paths/${p.id}`);
    } catch (x) { setErr((x as Error).message); }
  };
  const minutes = steps.reduce((a, s) => a + (byId[s.scenario_id]?.duration_minutes ?? 0), 0);
  return (
    <form onSubmit={save}>
      <header className="page-head"><div><h1>{id ? t("Edit learning path") : t("New learning path")}</h1>
        <p className="muted">{t("Order scenarios from easy to hard. Each step unlocks when the learner passes the one before.")}</p></div>
        <button className="primary" disabled={!steps.length || !f.title.trim()}>{t("Save path")}</button></header>
      {err && <div className="error">{err}</div>}
      <div className="two-col">
        <Card>
          <label>{t("Title")}<input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} required maxLength={120} placeholder={t("e.g. New-joiner sales onboarding")} /></label>
          <label>{t("Description")}<textarea rows={3} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} maxLength={2000} /></label>
          <div className="row gap wrap">
            <label>{t("Pass mark per step")}<input type="number" min={0} max={100} value={f.pass_mark} onChange={(e) => setF({ ...f, pass_mark: +e.target.value })} /></label>
            <label>{t("Visible to")}<select value={f.team} onChange={(e) => setF({ ...f, team: e.target.value })}>
              <option value="">{t("Everyone")}</option><option value={user?.team}>{t("Team {name}", { name: user?.team ?? "" })}</option></select></label>
            <label className="row gap"><input type="checkbox" checked={f.is_published} onChange={(e) => setF({ ...f, is_published: e.target.checked })} />{t("Published")}</label>
          </div>
        </Card>
        <Card>
          <h3>{t("Steps")} <small className="muted">{steps.length} · ⏱ {t("{n} min", { n: minutes })}</small></h3>
          <ol className="builder-steps">{steps.map((s, i) => {
            const sc = byId[s.scenario_id];
            return (
              <li key={s.scenario_id} className="row gap">
                <span className="step-num">{i + 1}</span>
                <span className="grow"><b>{sc?.title ?? s.scenario_id}</b>{sc && <> <Badge tone={sc.difficulty}>{t(sc.difficulty)}</Badge></>}</span>
                <input type="number" min={0} max={100} placeholder={String(f.pass_mark)} title={t("Pass mark for this step")} style={{ width: "4.5rem" }}
                  value={s.min_score} onChange={(e) => setSteps(steps.map((x, j) => j === i ? { ...x, min_score: e.target.value } : x))} />
                <button type="button" className="link" disabled={i === 0} onClick={() => move(i, -1)}>↑</button>
                <button type="button" className="link" disabled={i === steps.length - 1} onClick={() => move(i, 1)}>↓</button>
                <button type="button" className="link" onClick={() => setSteps(steps.filter((_, j) => j !== i))}>✕</button>
              </li>);
          })}</ol>
          <div className="row gap">
            <select className="grow" value={add} onChange={(e) => setAdd(e.target.value)}>
              <option value="">{t("Add a scenario…")}</option>
              {scen.filter((s) => !steps.some((x) => x.scenario_id === s.id)).map((s) => <option key={s.id} value={s.id}>{s.title} · {t(s.difficulty)}</option>)}
            </select>
            <button type="button" className="ghost" disabled={!add} onClick={() => { setSteps([...steps, { scenario_id: add, min_score: "" }]); setAdd(""); }}>＋ {t("Add")}</button>
          </div>
        </Card>
      </div>
    </form>
  );
}
