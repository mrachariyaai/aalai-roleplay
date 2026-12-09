import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { useT } from "../i18n";
import { Badge, Card, Loading, Stat } from "../components/ui";
import { STATUS_ICON, STATUS_LABEL } from "../components/Compliance";

type Flagged = {
  session_id: string; learner: string; team: string; scenario: string; framework: string; status: "pass" | "flagged" | "fail";
  score: number | null; ended_at: string | null; broken: { id: string; text: string; kind: string; severity: string; quote: string }[];
  needs_review: number; dismissed: number;
};
type Overview = {
  days: number; totals: { sessions: number; pass: number; flagged: number; fail: number; pass_rate: number | null };
  rules: { scenario: string; scenario_id: string; rule_id: string; text: string; kind: string; severity: string; checked: number; broken: number; review: number; breach_rate: number }[];
  learners: { learner_id: string; name: string; team: string; sessions: number; fail: number; flagged: number }[];
  flagged: Flagged[];
};

export default function Compliance() {
  const t = useT();
  const [days, setDays] = useState(30);
  const [d, setD] = useState<Overview | null>(null);
  useEffect(() => { setD(null); api.get<Overview>(`/compliance/overview?days=${days}`).then(setD); }, [days]);
  if (!d) return <Loading />;
  return (
    <>
      <header className="page-head">
        <div><h1>⚖️ {t("Compliance")}</h1>
          <p className="muted">{t("Results from compliance scenarios: which rules people break, who needs coaching, and every flagged attempt.")}</p></div>
        <div className="row gap">
          <select value={days} onChange={(e) => setDays(+e.target.value)}>
            {[7, 30, 90, 365].map((n) => <option key={n} value={n}>{t("Last {n} days", { n })}</option>)}</select>
          <button className="ghost" onClick={() => api.download(`/compliance/export.csv?days=${Math.max(days, 90)}`, "compliance.csv")}>⬇ {t("Audit CSV")}</button>
        </div>
      </header>
      <div className="stats-row">
        <Stat label={t("Compliance attempts")} value={d.totals.sessions} />
        <Stat label={t("Compliant")} value={d.totals.pass_rate != null ? `${d.totals.pass_rate}%` : "—"} />
        <Stat label={`🚩 ${t("Flagged")}`} value={d.totals.flagged} />
        <Stat label={`⛔ ${t("Failed")}`} value={d.totals.fail} />
      </div>
      {d.totals.sessions === 0 ? <Card><p className="muted">{t("No compliance attempts in this period. Scenarios with compliance rules show a ⚖️ badge in the library.")}</p></Card> : <>
        <section>
          <h2>{t("Needs attention")}</h2>
          {d.flagged.length === 0 ? <p className="muted">{t("Nothing flagged.")}</p> : (
            <table className="table">
              <thead><tr><th>{t("Result")}</th><th>{t("Learner")}</th><th>{t("Scenario")}</th><th>{t("What happened")}</th><th>{t("Score")}</th><th></th></tr></thead>
              <tbody>{d.flagged.map((f) => (
                <tr key={f.session_id}>
                  <td><Badge tone={f.status === "fail" ? "hard" : "medium"}>{STATUS_ICON[f.status]} {t(STATUS_LABEL[f.status])}</Badge></td>
                  <td>{f.learner}<br /><small className="muted">{f.ended_at && new Date(f.ended_at).toLocaleDateString()}</small></td>
                  <td>{f.scenario}<br /><small className="muted">{f.framework}</small></td>
                  <td>{f.broken.map((b) => <div key={b.id}>{b.kind === "forbidden" ? "🚫" : "❌"} {b.text}{b.quote && <small className="muted"> — “{b.quote.slice(0, 90)}”</small>}</div>)}
                    {f.needs_review > 0 && <div>🔎 {t("{n} finding(s) to check", { n: f.needs_review })}</div>}</td>
                  <td>{f.score ?? "—"}</td>
                  <td><Link to={`/report/${f.session_id}`}>{t("Review")} →</Link></td>
                </tr>))}</tbody>
            </table>)}
        </section>
        <div className="two-col">
          <section>
            <h2>{t("Rules broken most")}</h2>
            <table className="table compact">
              <thead><tr><th>{t("Rule")}</th><th>{t("Breach rate")}</th></tr></thead>
              <tbody>{d.rules.map((r) => (
                <tr key={r.scenario_id + r.rule_id}>
                  <td>{r.kind === "forbidden" ? "🚫" : "☑️"} {r.text}{r.severity === "critical" && <small className="muted"> · {t("critical")}</small>}<br /><small className="muted">{r.scenario}</small></td>
                  <td style={{ minWidth: 130 }}>
                    <div className="progress-bar"><span className="bad-bar" style={{ width: `${r.breach_rate}%` }} /></div>
                    <small>{r.breach_rate}% · {r.broken}/{r.checked}{r.review ? ` · 🔎${r.review}` : ""}</small></td>
                </tr>))}</tbody>
            </table>
          </section>
          <section>
            <h2>{t("By learner")}</h2>
            <table className="table compact">
              <thead><tr><th>{t("Learner")}</th><th>{t("Attempts")}</th><th>⛔</th><th>🚩</th></tr></thead>
              <tbody>{d.learners.map((l) => (
                <tr key={l.learner_id}><td>{l.name}<br /><small className="muted">{l.team}</small></td><td>{l.sessions}</td><td>{l.fail}</td><td>{l.flagged}</td></tr>))}</tbody>
            </table>
          </section>
        </div>
      </>}
    </>
  );
}
