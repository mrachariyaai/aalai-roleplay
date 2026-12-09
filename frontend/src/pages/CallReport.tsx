import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, Evaluation, Metrics } from "../api";
import { useApp } from "../context";
import { useT } from "../i18n";
import { Badge, Bar, Card, LevelBadge, Loading, ScoreRing, Stat, unq } from "../components/ui";
import { PlanCard } from "./Report";
import { CallRow } from "./Calls";

interface Objection { objection: string; how_handled: string; handled_well: boolean }
type CallEval = Evaluation & { insights?: { customer_profile: string; objections: Objection[]; practice_brief: string }; metrics?: Metrics };
type CallFull = CallRow & { turns: { index: number; speaker: "learner" | "persona"; text: string }[]; evaluation: CallEval | null; user_id: string };

export default function CallReport() {
  const { id } = useParams();
  const t = useT();
  const nav = useNavigate();
  const { user } = useApp();
  const [c, setC] = useState<CallFull | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => {
    let timer = 0;
    const load = () => api.get<CallFull>(`/calls/${id}`).then((x) => { setC(x); if (x.status === "PROCESSING") timer = window.setTimeout(load, 2500); });
    load();
    return () => window.clearTimeout(timer);
  }, [id]);
  if (!c) return <Loading />;
  const mine = c.user_id === user?.id;
  if (c.status === "PROCESSING") return (
    <Card className="center"><div className="spinner" /><h2>{t("Analysing {title}…", { title: c.title })}</h2>
      <p className="muted">{c.source === "audio" ? t("Transcribing the recording, separating the speakers and scoring the conversation. Long calls take a few minutes — you'll get a notification.")
        : t("Scoring the conversation…")}</p></Card>);
  if (c.status === "FAILED" || !c.evaluation) return (
    <Card><h2>{c.title}</h2><div className="error">{c.error || t("Analysis failed.")}</div><Link className="button ghost" to="/calls">{t("Back")}</Link></Card>);

  const e = c.evaluation, sc = e.scoring, ins = e.insights, m = e.metrics;
  const practise = async () => {
    setBusy(true); setErr("");
    try { const r = await api.post<{ scenario_id: string }>(`/calls/${c.id}/practice`); nav(`/scenario/${r.scenario_id}`); }
    catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  };
  const del = async () => { if (confirm(t("Delete this call analysis and its transcript?"))) { await api.del(`/calls/${c.id}`); nav("/calls"); } };

  return (
    <div className="report">
      <header className="page-head">
        <div>
          <small className="muted"><Link to="/calls">← {t("Real call analysis")}</Link>{c.owner && !mine && ` · ${c.owner.name}`} · {new Date(c.created_at).toLocaleString()}</small>
          <h1>📞 {c.title}</h1>
          <div className="row gap wrap">
            {sc && <LevelBadge level={sc.level} />}
            <Badge>{c.source === "audio" ? `🎙 ${t("Recording")}` : `📝 ${t("Transcript")}`}</Badge>
            {c.redacted > 0 && <Badge tone="lang">🔒 {t("{n} personal details masked", { n: c.redacted })}</Badge>}
          </div>
        </div>
        {mine && <div className="row gap">
          <button className="primary" disabled={busy} onClick={practise}>{c.practice_scenario_id ? `▶ ${t("Practise this customer")}` : busy ? t("Creating…") : `🎭 ${t("Turn into a practice roleplay")}`}</button>
          {!c.legal_hold && <button className="ghost" onClick={del}>{t("Delete")}</button>}</div>}
      </header>
      {err && <div className="error">{err}</div>}

      <div className="report-top">
        <Card className="center"><ScoreRing score={sc?.overall ?? e.overall_score} size={160} label={t("Overall")} /></Card>
        <Card className="grow"><h3>{t("Summary")}</h3><p>{e.summary}</p>
          {sc && <div className="breakdown">{(["content", "delivery", "outcome"] as const).map((k) => (
            <div key={k} className="breakdown-item"><Bar label={`${t(k === "content" ? "Conversation skills" : k === "delivery" ? "Delivery" : "Outcome")} · ${Math.round(sc.weights[k] * 100)}%`} value={sc.breakdown[k]} max={100} suffix="" /></div>))}</div>}
        </Card>
      </div>

      {ins && (
        <div className="two-col">
          <Card><h3>🧑‍💼 {t("The customer")}</h3><p>{ins.customer_profile}</p>
            {ins.practice_brief && <details><summary>{t("Practice brief")}</summary><p className="muted">{ins.practice_brief}</p></details>}</Card>
          <Card><h3>🛡 {t("Objections")}</h3>
            {ins.objections.length === 0 ? <p className="muted">{t("No clear objections in this call.")}</p> : ins.objections.map((o, i) => (
              <div key={i} className="objection"><b>{o.handled_well ? "✅" : "⚠️"} “{unq(o.objection)}”</b>{o.how_handled && <p className="muted">{o.how_handled}</p>}</div>))}</Card>
        </div>
      )}

      {(e.improvement_plan ?? []).length > 0 && (
        <section><h2 className="section-title">🚀 {t("What to work on")}</h2>
          <div className="plan-grid">{e.improvement_plan!.map((p, i) => <PlanCard key={p.competency} p={p} rank={i + 1} scenarioId={c.practice_scenario_id ?? ""} mine={false} />)}</div></section>)}

      <div className="two-col">
        <Card><h3>{t("Skill scorecard")}</h3>{e.criteria.map((cr) => (
          <div key={cr.name} className="criterion"><Bar label={`${cr.name} (×${cr.weight})`} value={cr.score} />
            {cr.evidence && <blockquote>“{unq(cr.evidence)}”</blockquote>}{cr.feedback && <p className="muted">{cr.feedback}</p>}</div>))}</Card>
        <div className="stack">
          {m && <div className="stats-row"><Stat label={t("Your talk ratio")} value={`${m.talk_ratio}%`} /><Stat label={t("Questions asked")} value={m.questions_asked} />
            <Stat label={t("Longest monologue")} value={t("{n} words", { n: m.longest_monologue_words })} />
            {c.duration_seconds != null && <Stat label={t("Duration")} value={`${Math.floor(c.duration_seconds / 60)}m ${c.duration_seconds % 60}s`} />}</div>}
          <Card><h3>✅ {t("Strengths")}</h3><ul>{e.strengths.map((x, i) => <li key={i}>{x}</li>)}</ul></Card>
          <Card><h3>🎯 {t("Improve")}</h3><ul>{e.improvements.map((x, i) => <li key={i}>{x}</li>)}</ul></Card>
        </div>
      </div>

      {e.better_responses.length > 0 && <Card><h3>✍️ {t("Stronger ways to say it")}</h3>{e.better_responses.map((b, i) => (
        <div key={i} className="rewrite">{b.original && <div><small>{t("You said")}</small><p className="said">“{unq(b.original)}”</p></div>}
          <div><small>{t("Try instead")}</small><p className="better">“{unq(b.suggested)}”</p>{b.why && <small className="muted">{b.why}</small>}</div></div>))}</Card>}

      <Card><h3>{t("Transcript")}</h3>
        {c.transcript_purged_at && <p className="muted purged-note">🗑️ {t("The transcript and quotes were deleted on {date} under your organisation's data-retention policy. Scores are kept.", { date: new Date(c.transcript_purged_at).toLocaleDateString() })}</p>}
        {c.turns.map((tn) => {
        const km = e.key_moments.find((k) => k.turn === tn.index);
        return (<div key={tn.index} className={`bubble ${tn.speaker} ${km ? `km ${km.type}` : ""}`}>
          <small>{tn.speaker === "learner" ? (mine ? t("You") : c.owner?.name) : t("Customer")}</small><p>{tn.text}</p>
          {km && <div className="km-note">{km.type === "positive" ? "👍" : "⚠️"} {km.comment}</div>}</div>);
      })}</Card>
    </div>
  );
}
