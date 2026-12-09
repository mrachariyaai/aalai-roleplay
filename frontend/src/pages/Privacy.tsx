import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { useT } from "../i18n";
import { Badge, Card, Loading, Stat } from "../components/ui";
import type { Policy } from "./MyData";

type Counts = { session_transcripts: number; turns: number; call_transcripts: number; sessions_deleted: number;
  notifications: number; audit_events: number; skipped_legal_hold: number };
type PolicyOut = { policy: Policy; last_run: { at: string; counts: Counts; by: string } | null; scheduler_hours: number; min_audit_days: number };
type Person = { id: string; name: string; email: string; role: string; team: string; active: boolean; legal_hold: boolean;
  erased_at: string | null; sessions: number; calls: number };
type Holds = { users: { id: string; name: string; email: string }[]; sessions: { id: string; learner: string; started_at: string }[];
  calls: { id: string; title: string; learner: string }[] };

const COUNT_LABEL: Record<keyof Counts, string> = {
  session_transcripts: "Practice transcripts", turns: "Transcript lines", call_transcripts: "Call transcripts",
  sessions_deleted: "Whole sessions", notifications: "Read notifications", audit_events: "Audit events",
  skipped_legal_hold: "Skipped (legal hold)",
};
const FIELDS: { key: keyof Policy; label: string; help: string }[] = [
  { key: "transcript_days", label: "Practice transcripts", help: "Delete transcript lines and quotes in reports; scores, feedback and coaching notes stay." },
  { key: "call_days", label: "Real-call transcripts", help: "Same for uploaded calls." },
  { key: "session_delete_days", label: "Whole sessions", help: "Delete sessions including scores (certificates stay)." },
  { key: "notification_days", label: "Read notifications", help: "" },
  { key: "audit_days", label: "Audit trail", help: "At least 365 days, or keep forever." },
];

export default function Privacy() {
  const t = useT();
  const [params] = useSearchParams();
  const [d, setD] = useState<PolicyOut | null>(null);
  const [draft, setDraft] = useState<Policy | null>(null);
  const [preview, setPreview] = useState<Counts | null>(null);
  const [people, setPeople] = useState<Person[]>([]);
  const [holds, setHolds] = useState<Holds | null>(null);
  const [q, setQ] = useState("");
  const [msg, setMsg] = useState<{ text: string; bad?: boolean } | null>(null);
  const [busy, setBusy] = useState("");
  const focus = params.get("user");

  const load = () => api.get<PolicyOut>("/privacy/policy").then((x) => { setD(x); setDraft(x.policy); });
  const loadPeople = () => api.get<Person[]>(`/privacy/users?q=${encodeURIComponent(q)}`).then(setPeople);
  const loadHolds = () => api.get<Holds>("/privacy/holds").then(setHolds);
  useEffect(() => { load(); loadHolds(); }, []);
  useEffect(() => { const h = setTimeout(loadPeople, 250); return () => clearTimeout(h); }, [q]);
  if (!d || !draft) return <Loading />;

  const run = async (key: string, fn: () => Promise<unknown>, ok?: string) => {
    setBusy(key); setMsg(null);
    try { await fn(); if (ok) setMsg({ text: ok }); } catch (e) { setMsg({ text: (e as Error).message, bad: true }); } finally { setBusy(""); }
  };
  const dirty = JSON.stringify(draft) !== JSON.stringify(d.policy);
  const save = () => run("save", async () => { const x = await api.put<PolicyOut>("/privacy/policy", draft); setD(x); setDraft(x.policy); setPreview(null); }, t("Policy saved."));
  const doPreview = () => run("preview", async () => setPreview((await api.post<{ counts: Counts }>("/privacy/purge?dry_run=true")).counts));
  const purgeNow = () => {
    if (!confirm(t("Permanently delete everything the policy marks as expired? This cannot be undone."))) return;
    run("purge", async () => { await api.post("/privacy/purge?dry_run=false"); setPreview(null); await load(); loadPeople(); }, t("Purge complete."));
  };
  const exportUser = (p: Person) => run(`x${p.id}`, () => api.download(`/privacy/users/${p.id}/export`, `aalai-data-${p.name.replace(/\W+/g, "-").toLowerCase()}.zip`));
  const hold = (p: Person) => {
    const reason = p.legal_hold ? "" : prompt(t("Reason for the legal hold (matter or ticket number)"));
    if (!p.legal_hold && !reason?.trim()) return;
    run(`h${p.id}`, async () => { await api.put(`/privacy/users/${p.id}/hold`, { hold: !p.legal_hold, reason }); loadPeople(); loadHolds(); });
  };
  const erase = (p: Person) => {
    const typed = prompt(t("This permanently deletes {name}'s sessions, calls, certificates and records and anonymises the account. Type their e-mail address to confirm:", { name: p.name }));
    if (typed == null) return;
    run(`e${p.id}`, async () => { await api.post(`/privacy/users/${p.id}/erase`, { confirm_email: typed }); loadPeople(); }, t("{name}'s data was erased.", { name: p.name }));
  };
  const lr = d.last_run;
  const anyHolds = holds && (holds.users.length + holds.sessions.length + holds.calls.length > 0);

  return (
    <>
      <header className="page-head">
        <div><h1>🛡️ {t("Data & privacy")}</h1>
          <p className="muted">{t("Retention policy, legal holds, and data-subject requests (access and erasure under DPDP / GDPR). Audio is never stored.")}</p></div>
      </header>
      {msg && <div className={`banner ${msg.bad ? "error" : ""}`}>{msg.text}</div>}

      <div className="two-col">
        <Card>
          <h3>{t("Retention policy")}</h3>
          <label className="radio-row"><input type="radio" checked={draft.storage_mode === "full"} onChange={() => setDraft({ ...draft, storage_mode: "full" })} />
            <span><b>{t("Keep transcripts")}</b><br /><small className="muted">{t("Transcripts are kept for coaching and review, then deleted on the schedule below.")}</small></span></label>
          <label className="radio-row"><input type="radio" checked={draft.storage_mode === "scores_only"} onChange={() => setDraft({ ...draft, storage_mode: "scores_only" })} />
            <span><b>{t("Scores only")}</b><br /><small className="muted">{t("Transcripts and quotes are deleted as soon as a session or call is scored. Managers cannot review what was said.")}</small></span></label>
          <table className="table compact retention-table"><tbody>{FIELDS.map((f) => (
            <tr key={f.key}><td>{t(f.label)}{f.help && <><br /><small className="muted">{t(f.help)}</small></>}</td>
              <td className="nowrap"><input type="number" min={0} max={3650} value={draft[f.key] as number}
                disabled={draft.storage_mode === "scores_only" && (f.key === "transcript_days" || f.key === "call_days")}
                onChange={(e) => setDraft({ ...draft, [f.key]: Math.max(0, +e.target.value || 0) })} /> {t("days")}
                <br /><small className="muted">{(draft[f.key] as number) ? "" : t("0 = keep")}</small></td></tr>))}
          </tbody></table>
          <div className="row gap"><button className="primary" disabled={!dirty || busy === "save"} onClick={save}>{t("Save policy")}</button>
            {dirty && <button className="ghost" onClick={() => setDraft(d.policy)}>{t("Discard")}</button>}</div>
        </Card>

        <Card>
          <h3>{t("Purge")}</h3>
          <p className="muted">{d.scheduler_hours > 0
            ? t("Runs automatically every {n} hours. Items on legal hold are always skipped.", { n: d.scheduler_hours })
            : t("Automatic purging is off (RETENTION_INTERVAL_HOURS=0); run it here.")}</p>
          {lr ? <p>{t("Last run {when} by {by}", { when: new Date(lr.at).toLocaleString(), by: lr.by === "scheduler" ? t("the scheduler") : t("an administrator") })}:
            {" "}{Object.entries(lr.counts).filter(([, v]) => v).map(([k, v]) => `${t(COUNT_LABEL[k as keyof Counts])} ${v}`).join(" · ") || t("nothing was due")}</p>
            : <p className="muted">{t("Has not run yet.")}</p>}
          <div className="row gap">
            <button className="ghost" disabled={dirty || !!busy} onClick={doPreview}>🔎 {t("Preview")}</button>
            <button className="primary danger" disabled={dirty || !!busy} onClick={purgeNow}>🗑️ {t("Purge now")}</button>
          </div>
          {dirty && <small className="muted">{t("Save the policy first.")}</small>}
          {preview && <div className="stats-row small-stats">
            {(Object.keys(COUNT_LABEL) as (keyof Counts)[]).map((k) => <Stat key={k} label={t(COUNT_LABEL[k])} value={preview[k]} />)}</div>}
        </Card>
      </div>

      {anyHolds && <section><h2>⚖️ {t("On legal hold")}</h2><Card>
        {holds!.users.map((u) => <div key={u.id}>👤 {u.name} <small className="muted">{u.email}</small></div>)}
        {holds!.sessions.map((s) => <div key={s.id}>🎭 <Link to={`/report/${s.id}`}>{t("Session of {name}", { name: s.learner })}</Link> <small className="muted">{new Date(s.started_at).toLocaleDateString()}</small></div>)}
        {holds!.calls.map((c) => <div key={c.id}>📞 <Link to={`/calls/${c.id}`}>{c.title}</Link> <small className="muted">{c.learner}</small></div>)}
      </Card></section>}

      <section>
        <div className="row between"><h2>{t("People")}</h2>
          <input className="people-search" placeholder={t("Search name or e-mail")} value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <table className="table">
          <thead><tr><th>{t("Person")}</th><th>{t("Role")}</th><th>{t("Sessions")}</th><th>{t("Calls")}</th><th>{t("Status")}</th><th /></tr></thead>
          <tbody>{people.map((p) => (
            <tr key={p.id} className={focus === p.id ? "highlight" : ""}>
              <td>{p.name}<br /><small className="muted">{p.erased_at ? t("erased {date}", { date: new Date(p.erased_at).toLocaleDateString() }) : p.email}</small></td>
              <td>{t(p.role)} · {p.team}</td><td>{p.sessions}</td><td>{p.calls}</td>
              <td>{p.erased_at ? <Badge>{t("Erased")}</Badge> : <>{p.legal_hold && <Badge tone="medium">⚖️ {t("Legal hold")}</Badge>}{!p.active && <Badge>{t("Inactive")}</Badge>}</>}</td>
              <td className="nowrap"><div className="row gap">{!p.erased_at && <>
                <button className="link" disabled={!!busy} onClick={() => exportUser(p)}>⬇ {t("Export")}</button>
                <button className="link" disabled={!!busy} onClick={() => hold(p)}>{p.legal_hold ? t("Lift hold") : t("Hold")}</button>
                <button className="link danger" disabled={!!busy || p.legal_hold} title={p.legal_hold ? t("Lift the legal hold first") : ""} onClick={() => erase(p)}>{t("Erase")}</button>
              </>}</div></td>
            </tr>))}</tbody>
        </table>
      </section>
    </>
  );
}
