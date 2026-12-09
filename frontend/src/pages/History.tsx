import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, SessionData } from "../api";
import { useT } from "../i18n";
import { Badge, Loading, scoreColor } from "../components/ui";

export default function History() {
  const t = useT();
  const [rows, setRows] = useState<SessionData[] | null>(null);
  useEffect(() => { api.get<SessionData[]>("/sessions").then(setRows); }, []);
  if (!rows) return <Loading />;
  return (
    <>
      <header className="page-head"><div><h1>{t("Session History")}</h1><p className="muted">{t("Every roleplay you've done, with reports.")}</p></div></header>
      <table className="table">
        <thead><tr><th>{t("Date")}</th><th>{t("Scenario")}</th><th>{t("Status")}</th><th>{t("Score")}</th><th /></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td>{new Date(r.started_at).toLocaleString()}</td>
              <td>{r.scenario?.title}</td>
              <td><Badge tone={r.status === "COMPLETED" ? "good" : r.status === "ACTIVE" ? "medium" : ""}>{t(r.status.toLowerCase())}</Badge></td>
              <td style={{ color: scoreColor(r.overall_score), fontWeight: 700 }}>{r.overall_score ?? "–"}</td>
              <td>{r.status === "ACTIVE" ? <Link to={`/session/${r.id}`}>{t("Resume →")}</Link> : <Link to={`/report/${r.id}`}>{t("View report →")}</Link>}</td>
            </tr>
          ))}
          {!rows.length && <tr><td colSpan={5} className="muted">{t("No sessions yet — head to the Practice Library.")}</td></tr>}
        </tbody>
      </table>
    </>
  );
}
