import { useEffect, useState } from "react";
import { api } from "../api";
import { useT } from "../i18n";
import { Badge, Loading } from "../components/ui";

interface Ev { id: string; event_type: string; actor: string | null; target: string | null; session_id: string | null; outcome: string; detail: string; created_at: string }

export default function AuditLog() {
  const t = useT();
  const [rows, setRows] = useState<Ev[] | null>(null);
  useEffect(() => { api.get<Ev[]>("/analytics/audit?limit=200").then(setRows); }, []);
  if (!rows) return <Loading />;
  return (
    <>
      <header className="page-head"><div><h1>{t("Audit Log")}</h1><p className="muted">{t("Immutable trail of consent, access and data changes.")}</p></div></header>
      <table className="table compact">
        <thead><tr><th>{t("Time")}</th><th>{t("Event")}</th><th>{t("Actor")}</th><th>{t("Target")}</th><th>{t("Session")}</th><th>{t("Outcome")}</th><th>{t("Detail")}</th></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.id}><td>{new Date(r.created_at).toLocaleString()}</td><td><code>{r.event_type}</code></td><td>{r.actor}</td><td>{r.target}</td>
            <td>{r.session_id}</td><td><Badge tone={r.outcome === "SUCCESS" ? "good" : "hard"}>{r.outcome}</Badge></td><td><small>{r.detail}</small></td></tr>))}</tbody>
      </table>
    </>
  );
}
