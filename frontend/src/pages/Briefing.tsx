import { useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, Scenario, SessionData, TurnResult } from "../api";
import { useApp } from "../context";
import { Badge, Card, Loading } from "../components/ui";

export default function Briefing() {
  const { id } = useParams();
  const [sp] = useSearchParams();
  const { meta, user } = useApp();
  const nav = useNavigate();
  const [s, setS] = useState<Scenario | null>(null);
  const [consent, setConsent] = useState(false);
  const [lang, setLang] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => { api.get<Scenario>(`/scenarios/${id}`).then((x) => { setS(x); setLang(x.language); }); }, [id]);
  if (!s) return <Loading />;

  const start = async () => {
    setBusy(true); setErr("");
    try {
      const r = await api.post<{ session: SessionData; opening: string } & TurnResult>("/sessions", {
        scenario_id: s.id, consent_transcript: consent, language: lang, assignment_id: sp.get("assignment") || undefined,
      });
      sessionStorage.setItem(`opening_${r.session.id}`, JSON.stringify({ audios: r.audios ?? [], text: r.opening }));
      nav(`/session/${r.session.id}`);
    } catch (e) { setErr((e as Error).message); setBusy(false); }
  };

  return (
    <div className="briefing">
      <header className="page-head">
        <div>
          <div className="row gap"><Badge>{s.category_label}</Badge><Badge tone={s.difficulty}>{s.difficulty}</Badge><Badge tone="lang">{s.language_label}</Badge></div>
          <h1>{s.title}</h1>
          <p className="muted">{s.description}</p>
        </div>
      </header>
      <div className="two-col">
        <Card>
          <h3>Your role</h3>
          <p><b>{s.learner_role}</b></p>
          <h3>Your objective</h3>
          <p>{s.learner_objective}</p>
          <h3>How you'll be scored</h3>
          <ul className="rubric">{s.rubric.map((r) => <li key={r.name}><b>{r.name}</b> <small>×{r.weight}</small><br /><span className="muted">{r.description}</span></li>)}</ul>
        </Card>
        <Card>
          <div className="persona-big">
            <div className="avatar lg">{s.persona_name.charAt(0)}</div>
            <div><h2>{s.persona_name}</h2><p className="muted">{s.persona_role}</p></div>
          </div>
          <p>{s.persona_personality}</p>
          {(user?.role !== "learner") && <p className="muted"><small>Hidden goals (managers only): {s.persona_hidden_goals}</small></p>}
          <label>Conversation language
            <select value={lang} onChange={(e) => setLang(e.target.value)}>
              {meta && Object.entries(meta.languages).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
          <div className="tips">
            <b>Tips</b>
            <ul><li>Use a headset in a quiet room.</li><li>Tap the mic, speak your turn, tap again to send.</li><li>Up to {s.max_turns} turns · ~{s.duration_minutes} minutes.</li></ul>
          </div>
          <label className="consent">
            <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
            <span>I consent to my voice being processed by AI speech services (Sarvam AI) and OpenAI to run this simulation, and to my transcript being stored for feedback. Audio is not stored. I can delete this session anytime.</span>
          </label>
          {err && <div className="error">{err}</div>}
          <button className="primary big" disabled={!consent || busy} onClick={start}>{busy ? "Connecting…" : "🎙️ Start roleplay"}</button>
        </Card>
      </div>
    </div>
  );
}
