import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, SessionData } from "../api";
import { Badge, Loading, scoreColor } from "../components/ui";

export default function History() {
  const [rows, setRows] = useState<SessionData[] | null>(null);
  useEffect(() => { api.get<SessionData[]>("/sessions").then(setRows); }, []);
  if (!rows) return <Loading />;
  return (
    <>
      <header className="page-head"><div><h1>Session History</h1><p className="muted">Every roleplay you've done, with reports.</p></div></header>
      <table className="table">
        <thead><tr><th>Date</th><th>Scenario</th><th>Status</th><th>Score</th><th /></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td>{new Date(r.started_at).toLocaleString()}</td>
              <td>{r.scenario?.title}</td>
              <td><Badge tone={r.status === "COMPLETED" ? "good" : r.status === "ACTIVE" ? "medium" : ""}>{r.status.toLowerCase()}</Badge></td>
              <td style={{ color: scoreColor(r.overall_score), fontWeight: 700 }}>{r.overall_score ?? "–"}</td>
              <td>{r.status === "ACTIVE" ? <Link to={`/session/${r.id}`}>Resume →</Link> : <Link to={`/report/${r.id}`}>View report →</Link>}</td>
            </tr>
          ))}
          {!rows.length && <tr><td colSpan={5} className="muted">No sessions yet — head to the Practice Library.</td></tr>}
        </tbody>
      </table>
    </>
  );
}
