import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { useT } from "../i18n";
import { Badge, Card, Loading, scoreColor } from "../components/ui";

interface Row { session_id: string; learner: { id: string; name: string; team: string }; scenario: { id: string; title: string };
  ended_at: string | null; overall_score: number | null; passed: boolean; comments: number; reviewed: boolean; ai_score: number | null; adjusted: boolean }

export default function Reviews() {
  const t = useT();
  const [status, setStatus] = useState("pending");
  const [rows, setRows] = useState<Row[] | null>(null);
  useEffect(() => { setRows(null); api.get<Row[]>(`/reviews?status=${status}`).then(setRows); }, [status]);
  return (
    <>
      <header className="page-head"><div><h1>{t("Review queue")}</h1>
        <p className="muted">{t("Listen back, coach on specific moments, and sign off or adjust the AI score.")}</p></div></header>
      <div className="tabs">{(["pending", "reviewed", "all"] as const).map((s) => (
        <button key={s} className={status === s ? "active" : ""} onClick={() => setStatus(s)}>{t(s === "pending" ? "To review" : s === "reviewed" ? "Reviewed" : "All")}</button>))}</div>
      {!rows ? <Loading /> : (
        <Card>
          {rows.length === 0 ? <p className="muted">{status === "pending" ? t("All caught up — nothing to review.") : t("No sessions.")}</p> : (
            <table className="table"><thead><tr><th>{t("Learner")}</th><th>{t("Scenario")}</th><th>{t("Completed")}</th><th>{t("Score")}</th><th>{t("Comments")}</th><th /></tr></thead>
              <tbody>{rows.map((r) => (
                <tr key={r.session_id}>
                  <td><b>{r.learner.name}</b><br /><small className="muted">{r.learner.team}</small></td>
                  <td>{r.scenario.title}</td>
                  <td><small>{r.ended_at ? new Date(r.ended_at).toLocaleString() : "—"}</small></td>
                  <td><b style={{ color: scoreColor(r.overall_score) }}>{r.overall_score != null ? Math.round(r.overall_score) : "—"}</b>
                    {r.adjusted && r.ai_score != null && <small className="muted"> ({t("AI")} {Math.round(r.ai_score)})</small>}
                    {" "}<Badge tone={r.passed ? "good" : "hard"}>{r.passed ? t("Passed") : t("Not passed")}</Badge></td>
                  <td>{r.comments || ""}</td>
                  <td><Link className={`button small ${r.reviewed ? "ghost" : "primary"}`} to={`/report/${r.session_id}`}>{r.reviewed ? t("Open") : t("Review")}</Link></td>
                </tr>))}</tbody></table>)}
        </Card>
      )}
    </>
  );
}
