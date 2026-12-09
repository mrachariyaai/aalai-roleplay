import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, SessionData } from "../api";
import { useApp } from "../context";
import { Badge, Bar, Card, Loading, ScoreRing, Stat, MOOD_EMOJI } from "../components/ui";

const OUTCOME: Record<string, [string, string]> = {
  achieved: ["Objective achieved", "good"], partially_achieved: ["Partially achieved", "medium"], not_achieved: ["Not achieved", "hard"],
};

export default function Report() {
  const { id } = useParams();
  const { user } = useApp();
  const nav = useNavigate();
  const [s, setS] = useState<SessionData | null>(null);
  useEffect(() => { api.get<SessionData>(`/sessions/${id}`).then(setS); }, [id]);
  if (!s) return <Loading />;
  const e = s.evaluation, m = s.metrics, sc = s.scenario!;
  const mine = s.learner?.id === user?.id;

  if (!e || !m) return (
    <Card><h2>{sc.title}</h2><p>This session was {s.status.toLowerCase()} without an evaluation.</p><Link to={`/scenario/${sc.id}`} className="button primary">Try again</Link></Card>
  );
  const [outLabel, outTone] = OUTCOME[e.outcome] ?? [e.outcome, ""];

  const del = async () => {
    if (!confirm("Delete this session's transcript and report permanently?")) return;
    await api.del(`/sessions/${id}`); nav("/history");
  };

  return (
    <div className="report">
      <header className="page-head">
        <div>
          <small className="muted">{mine ? "Your feedback report" : `Report for ${s.learner?.name}`} · {new Date(s.started_at).toLocaleString()}</small>
          <h1>{sc.title}</h1>
          <div className="row gap"><Badge tone={outTone}>{outLabel}</Badge><Badge tone={sc.difficulty}>{sc.difficulty}</Badge></div>
        </div>
        {mine && <div className="row gap"><Link className="button primary" to={`/scenario/${sc.id}`}>↻ Practise again</Link><button className="ghost" onClick={del}>Delete</button></div>}
      </header>

      <div className="report-top">
        <Card className="center"><ScoreRing score={e.overall_score} size={160} label="Overall" /></Card>
        <Card className="grow"><h3>Summary</h3><p>{e.summary}</p>{e.next_practice && <p className="muted"><b>Next:</b> {e.next_practice}</p>}</Card>
      </div>

      <div className="stats-row">
        <Stat label="Your talk ratio" value={`${m.talk_ratio}%`} />
        <Stat label="Questions asked" value={m.questions_asked} />
        <Stat label="Filler words" value={m.filler_count} />
        <Stat label="Words / min" value={m.words_per_minute ?? "–"} />
        <Stat label="Duration" value={`${Math.round(m.duration_seconds / 60)}m ${m.duration_seconds % 60}s`} />
        <Stat label="Hints used" value={m.hints_used} />
      </div>

      <div className="two-col">
        <Card>
          <h3>Skill scorecard</h3>
          {e.criteria.map((c) => (
            <div key={c.name} className="criterion">
              <Bar label={`${c.name} (×${c.weight})`} value={c.score} />
              {c.evidence && <blockquote>“{c.evidence}”</blockquote>}
              {c.feedback && <p className="muted">{c.feedback}</p>}
            </div>
          ))}
        </Card>
        <div className="stack">
          <Card><h3>✅ Strengths</h3><ul>{e.strengths.map((x, i) => <li key={i}>{x}</li>)}</ul></Card>
          <Card><h3>🎯 Improve</h3><ul>{e.improvements.map((x, i) => <li key={i}>{x}</li>)}</ul></Card>
          {Object.keys(m.filler_words).length > 0 && (
            <Card><h3>Filler words</h3><div className="row gap wrap">{Object.entries(m.filler_words).map(([k, v]) => <Badge key={k}>{k} × {v}</Badge>)}</div></Card>
          )}
        </div>
      </div>

      {e.better_responses.length > 0 && (
        <Card>
          <h3>✍️ Stronger ways to say it</h3>
          {e.better_responses.map((b, i) => (
            <div key={i} className="rewrite">
              <div><small>You said</small><p className="said">“{b.original}”</p></div>
              <div><small>Try instead</small><p className="better">“{b.suggested}”</p>{b.why && <small className="muted">{b.why}</small>}</div>
            </div>
          ))}
        </Card>
      )}

      <Card>
        <h3>Transcript</h3>
        {(s.turns ?? []).map((t, i) => {
          const km = e.key_moments.find((k) => k.turn === i);
          return (
            <div key={t.id} className={`bubble ${t.speaker} ${km ? `km ${km.type}` : ""}`}>
              <small>{t.speaker === "persona" ? sc.persona_name : (mine ? "You" : s.learner?.name)}{t.mood ? ` · ${MOOD_EMOJI[t.mood] ?? ""} ${t.mood}` : ""}</small>
              <p>{t.text}</p>
              {km && <div className="km-note">{km.type === "positive" ? "👍" : "⚠️"} {km.comment}</div>}
            </div>
          );
        })}
      </Card>
    </div>
  );
}
