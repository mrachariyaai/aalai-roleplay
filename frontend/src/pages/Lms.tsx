import { useEffect, useState } from "react";
import { api, Scenario } from "../api";
import { useT } from "../i18n";
import { Badge, Card, Loading } from "../components/ui";

interface Status { lrs_configured: boolean; lrs_endpoint: string | null; app_url: string; public_base_url_set: boolean; xapi_version: string; scorm_version: string }

export default function Lms() {
  const t = useT();
  const [st, setSt] = useState<Status | null>(null);
  const [scen, setScen] = useState<Scenario[]>([]);
  const [since, setSince] = useState("");
  const [mastery, setMastery] = useState(70);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState("");

  useEffect(() => { api.get<Status>("/lms/status").then(setSt); api.get<Scenario[]>("/scenarios").then(setScen); }, []);
  if (!st) return <Loading />;
  const q = since ? `?since=${since}` : "";
  const run = async (key: string, f: () => Promise<unknown>) => {
    setBusy(key); setMsg("");
    try { await f(); } catch (e) { setMsg((e as Error).message); } finally { setBusy(""); }
  };
  const xapiJson = () => run("xapi", async () => {
    const r = await api.get<{ statements: unknown[] }>(`/lms/xapi/statements${q}`);
    const url = URL.createObjectURL(new Blob([JSON.stringify(r.statements, null, 2)], { type: "application/json" }));
    Object.assign(document.createElement("a"), { href: url, download: "aalai-xapi-statements.json" }).click();
    setMsg(t("{n} statements exported", { n: r.statements.length }));
  });
  const sync = () => run("sync", async () => {
    const r = await api.post<{ sent: number; failed: number; detail: string }>(`/lms/xapi/sync${q}`);
    setMsg(t("Sent {n} statements to the LRS", { n: r.sent }) + (r.failed ? ` · ${t("failed")}: ${r.failed} (${r.detail})` : ""));
  });

  return (
    <>
      <header className="page-head"><div><h1>{t("LMS Integration")}</h1>
        <p className="muted">{t("Send results to your LMS with xAPI, export completions, or add scenarios to any SCORM LMS.")}</p></div></header>
      {msg && <div className="banner">{msg}</div>}
      <div className="two-col">
        <Card>
          <h3>📡 xAPI / LRS <small className="muted">v{st.xapi_version}</small></h3>
          <p>{st.lrs_configured ? <Badge tone="good">{t("Connected")}</Badge> : <Badge tone="medium">{t("Not configured")}</Badge>} {st.lrs_endpoint && <code>{st.lrs_endpoint}</code>}</p>
          <p className="muted"><small>{st.lrs_configured
            ? t("Every scored session is sent automatically (completed, passed/failed, earned certificate).")
            : t("Set LRS_ENDPOINT, LRS_USERNAME and LRS_PASSWORD on the server to send results automatically. You can still export statements below.")}</small></p>
          <label>{t("Only sessions completed since")}<input type="date" value={since} onChange={(e) => setSince(e.target.value)} /></label>
          <div className="row gap wrap" style={{ marginTop: ".6rem" }}>
            <button className="ghost" disabled={!!busy} onClick={xapiJson}>⬇ {t("xAPI statements (JSON)")}</button>
            <button className="ghost" disabled={!!busy} onClick={() => run("csv", () => api.download(`/lms/completions.csv${q}`, "aalai-completions.csv"))}>⬇ {t("Completions (CSV)")}</button>
            {st.lrs_configured && <button className="primary" disabled={!!busy} onClick={sync}>{busy === "sync" ? t("Sending…") : `↻ ${t("Re-send to LRS")}`}</button>}
          </div>
        </Card>
        <Card>
          <h3>📦 SCORM {st.scorm_version} {t("packages")}</h3>
          <p className="muted"><small>{t("Upload a package to your LMS as a SCORM 1.2 course. Learners sign in to aalai inside the LMS; their score and pass/fail are reported back.")}</small></p>
          {!st.public_base_url_set && <p className="warn-text"><small>⚠️ {t("Packages point to")} <code>{st.app_url}</code>. {t("Set PUBLIC_BASE_URL on the server if learners reach the app at a different address.")}</small></p>}
          <label>{t("Mastery score (pass mark)")}<input type="number" min={0} max={100} value={mastery} onChange={(e) => setMastery(+e.target.value)} /></label>
          <table className="table compact"><tbody>{scen.map((s) => (
            <tr key={s.id}><td>{s.title}<br /><small className="muted">{t(s.category_label)} · {s.language_label}</small></td>
              <td><button className="link" disabled={!!busy} onClick={() => run(s.id, () => api.download(`/lms/scorm/${s.id}.zip?mastery=${mastery}`, `aalai-${s.id}-scorm12.zip`))}>⬇ {t("Download")}</button></td></tr>))}</tbody></table>
        </Card>
      </div>
    </>
  );
}
