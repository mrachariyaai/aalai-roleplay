import { useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, Framework, Scenario, SessionData, TurnResult } from "../api";
import { useI18n } from "../i18n";
import { useApp } from "../context";
import { Badge, Card, Loading } from "../components/ui";
import PersonaAvatar from "../components/PersonaAvatar";
import { RulesCard } from "../components/Compliance";

export default function Briefing() {
  const { id } = useParams();
  const [sp] = useSearchParams();
  const { meta, user } = useApp();
  const nav = useNavigate();
  const [s, setS] = useState<Scenario | null>(null);
  const [consent, setConsent] = useState(false);
  const { t, lang: uiLang } = useI18n();
  const [lang, setLang] = useState("");
  const [fw, setFw] = useState<Framework | null>(null);
  const [focus, setFocus] = useState(sp.get("focus") || "");
  const [codeMix, setCodeMix] = useState(false);
  const [twist, setTwist] = useState(true);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => { api.get<Scenario>(`/scenarios/${id}`).then((x) => { setS(x); setLang(x.language); setCodeMix(x.language !== "en-IN"); }); }, [id]);
  useEffect(() => { api.get<Framework>(`/analytics/framework?lang=${uiLang}`).then(setFw).catch(() => {}); }, [uiLang]);
  if (!s) return <Loading />;

  const start = async () => {
    setBusy(true); setErr("");
    try {
      const r = await api.post<{ session: SessionData; opening: string } & TurnResult>("/sessions", {
        scenario_id: s.id, consent_transcript: consent, language: lang, assignment_id: sp.get("assignment") || undefined,
        focus: focus || undefined, code_mix: codeMix, twist,
      });
      sessionStorage.setItem(`opening_${r.session.id}`, JSON.stringify({ audios: r.audios ?? [], text: r.opening }));
      nav(`/session/${r.session.id}`);
    } catch (e) { setErr((e as Error).message); setBusy(false); }
  };

  return (
    <div className="briefing">
      <header className="page-head">
        <div>
          <div className="row gap"><Badge>{t(s.category_label)}</Badge><Badge tone={s.difficulty}>{t(s.difficulty)}</Badge><Badge tone="lang">{s.language_label}</Badge></div>
          <h1>{s.title}</h1>
          <p className="muted">{s.description}</p>
        </div>
      </header>
      <div className="two-col">
        <Card>
          <h3>{t("Your role")}</h3>
          <p><b>{s.learner_role}</b></p>
          <h3>{t("Your objective")}</h3>
          <p>{s.learner_objective}</p>
          <h3>{t("How you'll be scored")}</h3>
          <ul className="rubric">{s.rubric.map((r) => <li key={r.name}><b>{r.name}</b> <small>×{r.weight}</small><br /><span className="muted">{r.description}</span></li>)}</ul>
          {s.compliance && <RulesCard cfg={s.compliance} />}
        </Card>
        <Card>
          <div className="persona-big">
            <PersonaAvatar personaId={s.avatar_version != null ? s.persona_id : null} name={s.persona_name} size="lg" version={s.avatar_version ?? undefined} />
            <div><h2>{s.persona_name}</h2><p className="muted">{s.persona_role}</p></div>
          </div>
          <p>{s.persona_personality}</p>
          {(user?.role !== "learner") && <p className="muted"><small>{t("Hidden goals (managers only)")}: {s.persona_hidden_goals}</small></p>}
          <label>{t("Conversation language")}
            <select value={lang} onChange={(e) => setLang(e.target.value)}>
              {meta && Object.entries(meta.languages).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
          <label className="chip">
            <input type="checkbox" checked={codeMix} onChange={(e) => setCodeMix(e.target.checked)} />
            <span>{t("I mix languages (e.g. Hinglish) — transcribe code-mixed speech")}</span>
          </label>
          {(s.curveballs.length > 0 || s.persona_id) && (
            <label className="chip">
              <input type="checkbox" checked={twist} onChange={(e) => setTwist(e.target.checked)} />
              <span>🎲 {t("Surprise me: the persona may throw a curveball, so every attempt is different")}</span>
            </label>
          )}
          {fw && (
            <div>
              <small className="muted">{t("Practice focus (optional) — your report and coach hints will concentrate on it")}</small>
              <div className="focus-picker">
                <button type="button" className={!focus ? "active" : ""} onClick={() => setFocus("")}>{t("Everything")}</button>
                {Object.entries(fw.competencies).map(([k, c]) => (
                  <button type="button" key={k} title={c.description} className={focus === k ? "active" : ""} onClick={() => setFocus(k)}>{c.label}</button>
                ))}
              </div>
              {focus && fw.competencies[focus] && <p className="muted"><small>📘 <b>{fw.competencies[focus].techniques[0].name}</b> — {fw.competencies[focus].techniques[0].how}</small></p>}
            </div>
          )}
          <div className="tips">
            <b>{t("Tips")}</b>
            <ul><li>{t("Use a headset in a quiet room.")}</li><li>{t("In live mode just talk — you can interrupt the persona at any time.")}</li><li>{t("Up to {n} turns · ~{m} minutes.", { n: s.max_turns, m: s.duration_minutes })}</li></ul>
          </div>
          <label className="consent">
            <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
            <span>{meta?.providers.voice === "openai"
              ? t("I consent to my voice being processed by OpenAI to run this simulation, and to my transcript being stored for feedback. Audio is not stored. I can delete this session anytime.")
              : t("I consent to my voice being processed by AI speech services (Sarvam AI) and OpenAI to run this simulation, and to my transcript being stored for feedback. Audio is not stored. I can delete this session anytime.")}</span>
          </label>
          {err && <div className="error">{err}</div>}
          <button className="primary big" disabled={!consent || busy} onClick={start}>{busy ? t("Connecting…") : `🎙️ ${t("Start roleplay")}`}</button>
        </Card>
      </div>
    </div>
  );
}
