import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { useApp } from "../context";
import { useT } from "../i18n";
import { LearningPath } from "../paths";
import { Badge, Loading } from "../components/ui";

export default function Paths() {
  const t = useT();
  const { user } = useApp();
  const [rows, setRows] = useState<LearningPath[] | null>(null);
  useEffect(() => { api.get<LearningPath[]>("/paths").then(setRows); }, []);
  if (!rows) return <Loading />;
  const isMgr = user?.role !== "learner";
  const mine = rows.filter((p) => p.enrollment);
  const other = rows.filter((p) => !p.enrollment && (p.is_published || p.can_edit));
  const card = (p: LearningPath) => (
    <Link key={p.id} to={`/paths/${p.id}`} className="scenario-card path-card">
      <div className="sc-top">
        <Badge tone="lang">🧭 {t("{n} steps", { n: p.step_count })}</Badge>
        {p.team && <Badge>{p.team}</Badge>}
        {!p.is_published && <Badge tone="medium">{t("Draft")}</Badge>}
        {p.enrollment?.status === "COMPLETED" && <Badge tone="good">🏆 {t("Completed")}</Badge>}
      </div>
      <h3>{p.title}</h3>
      <p className="muted clamp">{p.description}</p>
      <div className="path-dots">{p.progress.steps.map((s) => <span key={s.step_id} className={`pdot ${s.state}`} title={s.title} />)}</div>
      <div className="progress-bar"><span style={{ width: `${p.progress.percent}%` }} /></div>
      <div className="sc-foot">
        <span>{t("{a} of {b} passed", { a: p.progress.passed, b: p.progress.total })}</span>
        <span>⏱ {t("{n} min", { n: p.minutes })}</span>
      </div>
      {p.enrollment?.due_date && p.enrollment.status !== "COMPLETED" && <small className="muted">{t("Due")} {new Date(p.enrollment.due_date).toLocaleDateString()}</small>}
    </Link>
  );
  return (
    <>
      <header className="page-head">
        <div><h1>{t("Learning paths")}</h1><p className="muted">{t("Step-by-step programmes: each scenario unlocks when you pass the one before. Finish a path to earn its certificate.")}</p></div>
        {isMgr && <Link className="button primary" to="/paths/new">＋ {t("New path")}</Link>}
      </header>
      {mine.length > 0 && <><h2 className="section-title">{t("My paths")}</h2><div className="grid">{mine.map(card)}</div></>}
      <h2 className="section-title">{mine.length ? t("More paths") : t("Available paths")}</h2>
      <div className="grid">{other.map(card)}{!other.length && <p className="muted">{t("No other paths yet.")}</p>}</div>
    </>
  );
}
