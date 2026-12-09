import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, Comparison, PlanItem, SessionData } from "../api";
import { useApp } from "../context";
import { useT } from "../i18n";
import { reportToLms } from "../lms";
import { Badge, Bar, Card, Delta, LevelBadge, Loading, ScoreRing, Stat, MOOD_EMOJI, unq } from "../components/ui";
import { CommentBox, CommentThread, ReviewBanner, ReviewData, ReviewPanel } from "../components/Coaching";
import { BadgeT, Engagement, getEngagement } from "../engagement";
import { CompliancePanel, STATUS_ICON, STATUS_LABEL } from "../components/Compliance";

const OUTCOME: Record<string, [string, string]> = {
  achieved: ["Objective achieved", "good"], partially_achieved: ["Partially achieved", "medium"], not_achieved: ["Not achieved", "hard"],
};
const PART_LABEL: Record<string, string> = { content: "Conversation skills", delivery: "Delivery", outcome: "Outcome" };

export default function Report() {
  const { id } = useParams();
  const { user } = useApp();
  const t = useT();
  const nav = useNavigate();
  const [s, setS] = useState<SessionData | null>(null);
  const [rv, setRv] = useState<ReviewData | null>(null);
  const [commenting, setCommenting] = useState<number | null>(null);
  const loadReview = () => api.get<ReviewData>(`/sessions/${id}/review`).then(setRv).catch(() => {});
  useEffect(() => { api.get<SessionData>(`/sessions/${id}`).then(setS); loadReview(); }, [id]);
  const [sentToLms, setSentToLms] = useState(false);
  const [eng, setEng] = useState<Engagement | null>(null);
  useEffect(() => { getEngagement().then(setEng).catch(() => {}); }, [id]);
  const sessionBadges: BadgeT[] = eng?.badges.filter((b) => b.session_id === id) ?? [];
  useEffect(() => {  // launched from a SCORM package: hand the result back to the LMS
    if (!s?.evaluation || s.learner?.id !== user?.id || s.status !== "COMPLETED") return;
    const sc = s.evaluation.scoring;
    setSentToLms(reportToLms({ scenario_id: s.scenario_id, session_id: s.id, score: s.overall_score ?? 0,
      passed: sc ? sc.passed : (s.overall_score ?? 0) >= 70, level: sc?.level, certificate: s.certificate?.code ?? null }));
  }, [s, user?.id]);
  if (!s) return <Loading />;
  const e = s.evaluation, m = s.metrics, sc = s.scenario!;
  const mine = s.learner?.id === user?.id;

  if (!e || !m) return (
    <Card><h2>{sc.title}</h2><p>{t("This session ended without an evaluation.")}</p><Link to={`/scenario/${sc.id}`} className="button primary">{t("Try again")}</Link></Card>
  );
  const [outLabel, outTone] = OUTCOME[e.outcome] ?? [e.outcome, ""];
  const scoring = e.scoring;
  const plan = e.improvement_plan ?? [];

  const addComment = async (body: string, kind: string, turn_id: number | null = null) => {
    await api.post(`/sessions/${id}/comments`, { body, kind, turn_id }); setCommenting(null); loadReview();
  };
  const delComment = async (c: { id: string }) => { await api.del(`/sessions/${id}/comments/${c.id}`); loadReview(); };
  const reviewed = async () => { setS(await api.get<SessionData>(`/sessions/${id}`)); loadReview(); };
  const general = (rv?.comments ?? []).filter((c) => c.turn_id == null);
  const canKind = !mine;

  const toggleHold = async () => {
    const reason = s.legal_hold ? "" : prompt(t("Reason for the legal hold (matter or ticket number)"));
    if (!s.legal_hold && !reason?.trim()) return;
    await api.put(`/privacy/sessions/${id}/hold`, { hold: !s.legal_hold, reason });
    setS({ ...s, legal_hold: !s.legal_hold });
  };
  const del = async () => {
    if (!confirm(t("Delete this session's transcript and report permanently?"))) return;
    await api.del(`/sessions/${id}`); nav("/history");
  };

  return (
    <div className="report">
      <header className="page-head">
        <div>
          <small className="muted">{mine ? t("Your feedback report") : t("Report for {name}", { name: s.learner?.name })} · {new Date(s.started_at).toLocaleString()}</small>
          <h1>{sc.title}</h1>
          <div className="row gap wrap">
            <Badge tone={outTone}>{t(outLabel)}</Badge><Badge tone={sc.difficulty}>{t(sc.difficulty)}</Badge>
            {scoring && <LevelBadge level={scoring.level} />}
            {scoring && <Badge tone={scoring.passed ? "good" : "hard"}>{scoring.passed ? t("Passed") : t("Not yet passed")} · {t("pass mark {n}", { n: scoring.pass_mark })}</Badge>}
            {s.compliance_status && <Badge tone={s.compliance_status === "pass" ? "good" : s.compliance_status === "fail" ? "hard" : "medium"}>{STATUS_ICON[s.compliance_status]} {t(STATUS_LABEL[s.compliance_status])}</Badge>}
            {s.legal_hold && <Badge tone="medium">⚖️ {t("Legal hold")}</Badge>}
            {s.focus && <Badge tone="lang">🎯 {t("Focus")}: {plan.find((p) => p.competency === s.focus)?.label ?? s.focus}</Badge>}
          </div>
        </div>
        {mine && <div className="row gap"><Link className="button primary" to={`/scenario/${sc.id}${plan[0] ? `?focus=${plan[0].competency}` : ""}`}>↻ {t("Practise again")}</Link>{!s.legal_hold && <button className="ghost" onClick={del}>{t("Delete")}</button>}</div>}
        {user?.role === "admin" && <button className="ghost small" onClick={toggleHold}>{s.legal_hold ? `🔓 ${t("Lift legal hold")}` : `⚖️ ${t("Place on legal hold")}`}</button>}
      </header>

      {rv?.review && <ReviewBanner r={rv.review} />}
      {eng && (!s.learner || s.learner.id === user?.id) && (sessionBadges.length > 0 || eng.week_sessions > 0) && (
        <div className="banner eng-banner">
          <span>🔥 <b>{t("{n}-day streak", { n: eng.streak })}</b></span>
          <span>📅 {t("{a} of {b} this week", { a: eng.week_sessions, b: eng.goal })}{eng.goal_met ? " ✅" : ""}</span>
          {sessionBadges.map((b) => <span key={b.key} className="new-badge" title={b.description}>{b.icon} <b>{t("New badge")}:</b> {t(b.title)}</span>)}
          <Link to="/engagement">{t("Goals & badges")} →</Link>
        </div>
      )}
      {s.twist && <div className="banner twist-banner">🎲 <span><b>{t("Curveball in this attempt")}:</b> {s.twist}</span></div>}
      {sentToLms && <div className="banner">📤 {t("Your result has been sent to your learning platform.")}</div>}
      {s.certificate && s.certificate.status === "valid" && mine && (
        <div className="banner cert-banner">🎓 <b>{t("Certificate earned!")}</b> {t("You passed this scenario.")}
          <button className="primary small" onClick={() => api.download(`/certificates/${s.certificate!.id}/pdf`, `certificate-${s.certificate!.code}.pdf`)}>⬇ {t("Download PDF")}</button>
          <Link className="button ghost small" to="/certificates">{t("All certificates")}</Link>
        </div>
      )}
      {e.compliance && <CompliancePanel sessionId={s.id} result={e.compliance} canReview={!!rv?.can_review}
        onJump={(i) => document.getElementById(`turn-${i}`)?.scrollIntoView({ behavior: "smooth", block: "center" })}
        onChanged={(c, score) => setS((x) => x && { ...x, overall_score: score, compliance_status: c.status, evaluation: x.evaluation && { ...x.evaluation, compliance: c } })} />}
      <div className="report-top">
        <Card className="center">
          <ScoreRing score={scoring?.overall ?? e.overall_score} size={160} label={t("Overall")} />
          {e.comparison && <CompareLine c={e.comparison} />}
        </Card>
        <Card className="grow">
          <h3>{t("Summary")}</h3><p>{e.summary}</p>
          {scoring && (
            <div className="breakdown">
              {(["content", "delivery", "outcome"] as const).map((k) => (
                <div key={k} className="breakdown-item">
                  <Bar label={`${t(PART_LABEL[k])} · ${Math.round(scoring.weights[k] * 100)}%`} value={scoring.breakdown[k]} max={100} suffix="" />
                  {e.comparison?.breakdown_delta?.[k] != null && <Delta value={e.comparison.breakdown_delta[k]} />}
                </div>
              ))}
              {scoring.adjustments.map((a, i) => <p key={i} className="adjustment">{a.points > 0 ? "+" : ""}{a.points} · {t(a.reason)}</p>)}
            </div>
          )}
        </Card>
      </div>

      {plan.length > 0 && (
        <section>
          <h2 className="section-title">🚀 {t("Your improvement plan")}</h2>
          <div className="plan-grid">{plan.map((p, i) => <PlanCard key={p.competency} p={p} rank={i + 1} scenarioId={sc.id} mine={mine} />)}</div>
        </section>
      )}

      <div className="two-col">
        <Card>
          <h3>{t("Skill scorecard")}</h3>
          {e.criteria.map((c) => {
            const d = e.comparison?.criteria_delta.find((x) => x.name === c.name);
            return (
              <div key={c.name} className="criterion">
                <div className="row gap"><div className="grow"><Bar label={`${c.name} (×${c.weight})`} value={c.score} /></div>{d && <Delta value={d.delta} />}</div>
                {c.evidence && <blockquote>“{unq(c.evidence)}”</blockquote>}
                {c.feedback && <p className="muted">{c.feedback}</p>}
              </div>
            );
          })}
        </Card>
        <div className="stack">
          {e.delivery ? (
            <Card>
              <h3>{t("Delivery")} <small className="muted">{Math.round(e.delivery.score)}/100</small></h3>
              <table className="table compact delivery">
                <thead><tr><th>{t("Measure")}</th><th>{t("You")}</th><th>{t("Target")}</th><th /></tr></thead>
                <tbody>{e.delivery.components.map((c) => (
                  <tr key={c.key} title={c.tip}>
                    <td>{t(c.name)}{c.score < 7 && <><br /><small className="muted">{t(c.tip)}</small></>}</td>
                    <td><b>{c.value}</b></td><td className="muted">{c.target}</td>
                    <td><span className={`dot ${c.score >= 8 ? "good" : c.score >= 5 ? "warn" : "bad"}`} /></td>
                  </tr>))}</tbody>
              </table>
            </Card>
          ) : (
            <div className="stats-row">
              <Stat label={t("Your talk ratio")} value={`${m.talk_ratio}%`} />
              <Stat label={t("Questions asked")} value={m.questions_asked} />
              <Stat label={t("Filler words")} value={m.filler_count} />
            </div>
          )}
          <Card><h3>✅ {t("Strengths")}</h3><ul>{e.strengths.map((x, i) => <li key={i}>{x}</li>)}</ul></Card>
          <Card><h3>🎯 {t("Improve")}</h3><ul>{e.improvements.map((x, i) => <li key={i}>{x}</li>)}</ul></Card>
          {Object.keys(m.filler_words).length > 0 && (
            <Card><h3>{t("Filler words")}</h3><div className="row gap wrap">{Object.entries(m.filler_words).map(([k, v]) => <Badge key={k}>{k} × {v}</Badge>)}</div></Card>
          )}
        </div>
      </div>

      <div className="stats-row">
        <Stat label={t("Words / min")} value={m.words_per_minute ?? "–"} />
        <Stat label={t("Duration")} value={`${Math.floor(m.duration_seconds / 60)}m ${Math.round(m.duration_seconds % 60)}s`} />
        <Stat label={t("Your turns")} value={m.learner_turns} />
        <Stat label={t("Hints used")} value={m.hints_used} />
        {m.interruptions != null && <Stat label={t("Interruptions")} value={m.interruptions} />}
      </div>

      {e.better_responses.length > 0 && (
        <Card>
          <h3>✍️ {t("Stronger ways to say it")}</h3>
          {e.better_responses.map((b, i) => (
            <div key={i} className="rewrite">
              {b.original && <div><small>{t("You said")}</small><p className="said">“{unq(b.original)}”</p></div>}
              <div><small>{t("Try instead")}</small><p className="better">“{unq(b.suggested)}”</p>{b.why && <small className="muted">{b.why}</small>}</div>
            </div>
          ))}
        </Card>
      )}

      {rv?.can_review && <ReviewPanel sessionId={s.id} data={rv} aiScore={e.review?.ai_score ?? s.overall_score ?? 0} onSaved={reviewed} />}

      <Card>
        <h3>💬 {t("Coaching conversation")}</h3>
        <p className="muted"><small>{mine ? t("Ask your manager a question, or reply to their comments. Comment on a single line from the transcript below.")
          : t("Leave feedback for the learner. Use the 💬 button on a transcript line to comment on that moment.")}</small></p>
        <CommentThread items={general} me={user?.id} onDelete={delComment} />
        <CommentBox onSend={(b, k) => addComment(b, k)} canKind={canKind} />
      </Card>

      <Card>
        <h3>{t("Transcript")}</h3>
        {s.transcript_purged_at && <p className="muted purged-note">🗑️ {t("The transcript and quotes were deleted on {date} under your organisation's data-retention policy. Scores and coaching notes are kept.", { date: new Date(s.transcript_purged_at).toLocaleDateString() })}</p>}
        {(s.turns ?? []).map((tn, i) => {
          const km = e.key_moments.find((k) => k.turn === i);
          const breach = e.compliance?.rules.find((f) => f.turn === i && (f.status === "violated" || f.status === "missed") && !f.dismissed);
          return (
            <div key={tn.id} id={`turn-${i}`} className={`bubble ${tn.speaker} ${km ? `km ${km.type}` : ""}${breach ? " breach" : ""}`}>
              <small>{tn.speaker === "persona" ? sc.persona_name : (mine ? t("You") : s.learner?.name)}{tn.mood ? ` · ${MOOD_EMOJI[tn.mood] ?? ""} ${t(tn.mood)}` : ""}</small>
              <p>{tn.text}</p>
              {breach && <div className="km-note breach-note">⚖️ {breach.text}</div>}
              {km && <div className="km-note">{km.type === "positive" ? "👍" : "⚠️"} {km.comment}</div>}
              <CommentThread items={(rv?.comments ?? []).filter((c) => c.turn_id === tn.id)} me={user?.id} onDelete={delComment} />
              {commenting === tn.id
                ? <CommentBox autoFocus canKind={canKind} onSend={(b, k) => addComment(b, k, tn.id)} onCancel={() => setCommenting(null)} />
                : <button className="link small turn-comment" onClick={() => setCommenting(tn.id)}>💬 {t("Comment")}</button>}
            </div>
          );
        })}
      </Card>
    </div>
  );
}

function CompareLine({ c }: { c: Comparison }) {
  const t = useT();
  if (c.previous_score == null || c.overall_delta == null) return null;
  return <p className="compare">{t("Last attempt")}: <b>{Math.round(c.previous_score)}</b> <Delta value={c.overall_delta} /></p>;
}

export function PlanCard({ p, rank, scenarioId, mine }: { p: PlanItem; rank: number; scenarioId: string; mine: boolean }) {
  const t = useT();
  return (
    <Card className={`plan-card ${p.is_focus ? "focus" : ""}`}>
      <div className="plan-head">
        <span className="rank">{rank}</span>
        <div className="grow"><h3>{p.label}</h3>{p.score != null && <small className="muted">{t("Current")}: {Math.round(p.score)}/100</small>}</div>
        {p.is_focus && <Badge tone="lang">🎯 {t("Your focus")}</Badge>}
      </div>
      {p.what_happened && <p>{p.what_happened}</p>}
      {p.evidence && <blockquote>“{unq(p.evidence)}”</blockquote>}
      {p.personal_tip && <div className="tip"><b>{t("Next time")}:</b> {p.personal_tip}</div>}
      {p.example_phrase && <div className="phrase">💬 “{unq(p.example_phrase)}”</div>}
      <div className="technique"><b>📘 {p.technique.name}</b><p>{p.technique.how}</p></div>
      {p.more_techniques.length > 0 && (
        <details><summary>{t("More techniques")}</summary>
          {p.more_techniques.map((x) => <p key={x.name}><b>{x.name}</b> — {x.how}</p>)}
        </details>
      )}
      {p.delivery_issues.length > 0 && (
        <ul className="issues">{p.delivery_issues.map((d) => <li key={d.name}><b>{t(d.name)}</b>: {d.value} ({t("target")} {d.target}) — {t(d.tip)}</li>)}</ul>
      )}
      <div className="drill"><b>🏋️ {t("Drill")}:</b> {p.drill}</div>
      {mine && (
        <div className="row gap wrap plan-actions">
          <Link className="button primary small" to={`/scenario/${p.practice.retry_scenario_id || scenarioId}?focus=${p.competency}`}>↻ {t("Retry with this focus")}</Link>
          {p.practice.recommended.map((r) => (
            <Link key={r.id} className="button ghost small" to={`/scenario/${r.id}?focus=${p.competency}`}>{r.title} · {t(r.difficulty)}</Link>
          ))}
        </div>
      )}
    </Card>
  );
}
