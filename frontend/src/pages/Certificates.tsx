import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, Certificate } from "../api";
import { useApp } from "../context";
import { useT } from "../i18n";
import { Badge, Card, LevelBadge, Loading, scoreColor } from "../components/ui";

export default function Certificates() {
  const { user } = useApp();
  const t = useT();
  const isMgr = user?.role !== "learner";
  const [scope, setScope] = useState<"mine" | "team">("mine");
  const [rows, setRows] = useState<Certificate[] | null>(null);
  const [msg, setMsg] = useState("");

  const load = () => api.get<Certificate[]>(`/certificates?scope=${scope}`).then(setRows);
  useEffect(() => { setRows(null); load(); }, [scope]);

  const download = (c: Certificate) => api.download(`/certificates/${c.id}/pdf`, `certificate-${c.code}.pdf`).catch((e) => setMsg(e.message));
  const copy = async (c: Certificate) => { await navigator.clipboard.writeText(c.verify_url); setMsg(t("Verification link copied")); };
  const revoke = async (c: Certificate) => {
    const reason = prompt(t("Reason for revoking this certificate?"));
    if (reason === null) return;
    await api.post(`/certificates/${c.id}/revoke`, { reason }); load();
  };

  return (
    <>
      <header className="page-head">
        <div><h1>{t("Certificates")}</h1><p className="muted">{t("Earned automatically when you pass a scenario. Each one has a public verification link.")}</p></div>
        {isMgr && <div className="tabs small"><button className={scope === "mine" ? "active" : ""} onClick={() => setScope("mine")}>{t("Mine")}</button>
          <button className={scope === "team" ? "active" : ""} onClick={() => setScope("team")}>{t("Team")}</button></div>}
      </header>
      {msg && <p className="muted">{msg}</p>}
      {!rows ? <Loading /> : !rows.length ? (
        <Card><p>{t("No certificates yet.")} <Link to="/">{t("Pass a scenario to earn one →")}</Link></p></Card>
      ) : (
        <div className="cert-grid">
          {rows.map((c) => (
            <Card key={c.code} className={`cert-card ${c.status}`}>
              <div className="cert-ribbon">🎓</div>
              {scope === "team" && <small className="muted">{c.learner_name} · {c.team}</small>}
              <h3>{c.scenario_title}</h3>
              <div className="row gap wrap">
                <b style={{ color: scoreColor(c.score), fontSize: "1.4rem" }}>{Math.round(c.score)}</b><span className="muted">/100</span>
                <LevelBadge level={c.level} />
                {c.status === "revoked" && <Badge tone="hard">{t("Revoked")}</Badge>}
              </div>
              <small className="muted">{t("Issued")} {new Date(c.updated_at).toLocaleDateString()} · <code>{c.code}</code></small>
              {c.status === "revoked" && c.revoked_reason && <small className="muted">{t("Reason")}: {c.revoked_reason}</small>}
              <div className="row gap wrap plan-actions">
                <button className="primary small" onClick={() => download(c)}>⬇ {t("PDF")}</button>
                <button className="ghost small" onClick={() => copy(c)}>🔗 {t("Copy verify link")}</button>
                {c.session_id && <Link className="button ghost small" to={`/report/${c.session_id}`}>{t("Report")}</Link>}
                {isMgr && scope === "team" && c.status === "valid" && <button className="danger small" onClick={() => revoke(c)}>{t("Revoke")}</button>}
              </div>
            </Card>
          ))}
        </div>
      )}
    </>
  );
}
