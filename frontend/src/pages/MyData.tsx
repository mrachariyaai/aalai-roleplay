import { useEffect, useState } from "react";
import { api } from "../api";
import { useT } from "../i18n";
import { Card, Loading } from "../components/ui";

export type Policy = {
  storage_mode: "full" | "scores_only"; transcript_days: number; call_days: number; session_delete_days: number;
  notification_days: number; audit_days: number;
};
type Me = { policy: Policy; sessions: number; calls: number; legal_hold: boolean };

export const keptFor = (days: number, t: ReturnType<typeof useT>) =>
  days ? t("deleted automatically after {n} days", { n: days }) : t("no automatic deletion");

export default function MyData() {
  const t = useT();
  const [d, setD] = useState<Me | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");
  useEffect(() => { api.get<Me>("/privacy/me").then(setD); }, []);
  if (!d) return <Loading />;
  const p = d.policy;

  const exportAll = async () => {
    setBusy(true); setMsg("");
    try { await api.download("/privacy/me/export", "my-aalai-data.zip"); setMsg(t("Your download has started.")); }
    catch (e) { setMsg((e as Error).message); } finally { setBusy(false); }
  };
  const requestErasure = async () => {
    setBusy(true);
    try {
      await api.post("/privacy/me/erasure-request", { reason });
      setAsking(false); setMsg(t("Your request was sent to the administrators. They will confirm before anything is deleted."));
    } catch (e) { setMsg((e as Error).message); } finally { setBusy(false); }
  };

  return (
    <>
      <header className="page-head">
        <div><h1>🔒 {t("My data")}</h1>
          <p className="muted">{t("What this platform keeps about you, for how long, and how to get a copy or have it erased.")}</p></div>
      </header>
      {msg && <div className="banner">{msg}</div>}
      <div className="two-col">
        <Card>
          <h3>{t("What is kept")}</h3>
          <ul className="kept-list">
            <li>🎙️ <b>{t("Voice recordings")}</b>: {t("never stored. Your voice is transcribed as you speak and the audio is discarded.")}</li>
            <li>📝 <b>{t("Practice transcripts")}</b>: {p.storage_mode === "scores_only"
              ? t("not kept. Only scores and feedback are stored once a session is scored.")
              : keptFor(p.transcript_days, t)}</li>
            <li>📞 <b>{t("Real-call transcripts")}</b>: {p.storage_mode === "scores_only" ? t("not kept after analysis.") : keptFor(p.call_days, t)}</li>
            <li>📊 <b>{t("Scores and reports")}</b>: {keptFor(p.session_delete_days, t)}</li>
            <li>🔐 <b>{t("Audit trail")}</b>: {keptFor(p.audit_days, t)}</li>
          </ul>
          <p className="muted">{t("Practice sessions: {s} · analysed calls: {c}.", { s: d.sessions, c: d.calls })}
            {" "}{t("You can delete any single session or call from its report.")}</p>
          {d.legal_hold && <p className="banner warn">⚖️ {t("Your records are on legal hold, so they cannot be deleted for now.")}</p>}
        </Card>
        <Card>
          <h3>{t("Your rights")}</h3>
          <p>{t("Download a copy of everything held about you: profile, transcripts, reports, scores, certificates, badges, notifications and the audit trail.")}</p>
          <button className="primary" disabled={busy} onClick={exportAll}>⬇ {t("Download my data (ZIP)")}</button>
          <hr />
          <p>{t("Ask for your account and data to be erased. An administrator confirms it; your certificates stop being verifiable.")}</p>
          {!asking ? <button className="ghost danger" onClick={() => setAsking(true)}>{t("Request erasure")}</button> : (
            <div className="stack">
              <textarea rows={3} placeholder={t("Optional: why (e.g. leaving the company)")} value={reason} onChange={(e) => setReason(e.target.value)} />
              <div className="row gap"><button className="primary danger" disabled={busy} onClick={requestErasure}>{t("Send request")}</button>
                <button className="ghost" onClick={() => setAsking(false)}>{t("Cancel")}</button></div>
            </div>)}
        </Card>
      </div>
    </>
  );
}
