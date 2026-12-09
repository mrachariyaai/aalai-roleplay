import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, Scenario } from "../api";
import { useApp } from "../context";
import { useT } from "../i18n";
import { Badge, Card, Loading } from "../components/ui";
import { ChallengeT, Engagement as Eng, getEngagement, Leaderboard, TeamRow } from "../engagement";

const DAY_LETTERS = ["M", "T", "W", "T", "F", "S", "S"];

function WeekDots({ start, days }: { start: string; days: string[] }) {
  const base = new Date(start + "T00:00:00");
  return (
    <div className="week-dots">
      {DAY_LETTERS.map((l, i) => {
        const d = new Date(base); d.setDate(base.getDate() + i);
        const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
        return <span key={i} className={days.includes(key) ? "on" : ""} title={key}>{l}</span>;
      })}
    </div>
  );
}

function GoalRing({ done, goal }: { done: number; goal: number }) {
  const r = 34, c = 2 * Math.PI * r, frac = Math.min(1, done / goal);
  return (
    <svg width="88" height="88" viewBox="0 0 88 88" className="goal-ring">
      <circle cx="44" cy="44" r={r} fill="none" stroke="#ece9ff" strokeWidth="9" />
      {frac > 0 && <circle cx="44" cy="44" r={r} fill="none" stroke={frac >= 1 ? "#16a34a" : "var(--brand)"} strokeWidth="9" strokeLinecap="round"
        strokeDasharray={`${c * frac} ${c}`} transform="rotate(-90 44 44)" />}
      <text x="44" y="50" textAnchor="middle" fontSize="18" fontWeight="700">{done}/{goal}</text>
    </svg>
  );
}

const fmtValue = (c: ChallengeT, v: number | null) => v == null ? "—" : c.metric === "sessions" ? String(v) : c.metric === "xp" ? `${v} XP` : `${v}`;

export default function Engagement() {
  const t = useT();
  const { user, meta } = useApp();
  const isMgr = user?.role !== "learner";
  const [sp, setSp] = useSearchParams();
  const [d, setD] = useState<Eng | null>(null);
  const [tab, setTab] = useState<"leaderboard" | "challenges" | "team">(sp.get("challenge") ? "challenges" : "leaderboard");
  const [period, setPeriod] = useState("week");
  const [scope, setScope] = useState("team");
  const [lb, setLb] = useState<Leaderboard | null>(null);
  const [chs, setChs] = useState<ChallengeT[] | null>(null);
  const [open, setOpen] = useState<ChallengeT | null>(null);
  const [team, setTeam] = useState<TeamRow[] | null>(null);
  const [editGoal, setEditGoal] = useState(false);
  const [lbTick, setLbTick] = useState(0);

  useEffect(() => { getEngagement().then(setD); }, []);
  useEffect(() => { if (tab === "leaderboard") api.get<Leaderboard>(`/engagement/leaderboard?period=${period}&scope=${scope}`).then(setLb); }, [tab, period, scope, lbTick]);
  const loadChallenges = () => api.get<ChallengeT[]>("/engagement/challenges").then(setChs);
  useEffect(() => { if (tab === "challenges") loadChallenges(); if (tab === "team" && isMgr) api.get<TeamRow[]>("/engagement/team").then(setTeam); }, [tab]);
  useEffect(() => { const id = sp.get("challenge"); if (id) api.get<ChallengeT>(`/engagement/challenges/${id}`).then(setOpen).catch(() => {}); }, [sp]);

  const prefs = async (body: { weekly_goal?: number; leaderboard_opt_in?: boolean }) => {
    const before = d;
    setD((x) => x && { ...x, ...(body.leaderboard_opt_in !== undefined ? { leaderboard_opt_in: body.leaderboard_opt_in } : {}),
      ...(body.weekly_goal ? { goal: body.weekly_goal } : {}) });  // optimistic, so the control responds at once
    try { setD(await api.patch<Eng>("/engagement/me", body)); setLbTick((n) => n + 1); } catch { setD(before); }
  };
  const openChallenge = async (c: ChallengeT) => setOpen(await api.get<ChallengeT>(`/engagement/challenges/${c.id}`));
  const joinLeave = async (c: ChallengeT) => {
    const res = await api.post<ChallengeT>(`/engagement/challenges/${c.id}/${c.joined ? "leave" : "join"}`);
    setOpen(res); loadChallenges();
  };

  if (!d) return <Loading />;
  const earned = d.badges.filter((b) => b.earned);
  const locked = d.badges.filter((b) => !b.earned);

  return (
    <>
      <header className="page-head">
        <div><h1>{t("Goals & badges")}</h1><p className="muted">{t("Little and often beats cramming. Keep your streak alive, hit your weekly goal and collect badges.")}</p></div>
      </header>

      <div className="eng-hero">
        <Card className="eng-card streak-card">
          <div className={`flame${d.streak ? " lit" : ""}`}>🔥</div>
          <div>
            <div className="big">{t("{n}-day streak", { n: d.streak })}</div>
            <small className="muted">{d.practised_today ? t("Done for today — see you tomorrow.") : d.streak ? t("Practise today to keep it going.") : t("Complete a roleplay to start a streak.")}</small>
            <div><small className="muted">{d.longest_streak === 1 ? t("Longest: 1 day") : t("Longest: {n} days", { n: d.longest_streak })}</small></div>
          </div>
        </Card>
        <Card className="eng-card">
          <GoalRing done={d.week_sessions} goal={d.goal} />
          <div>
            <div className="big">{d.goal_met ? t("Weekly goal met!") : t("{n} to go this week", { n: d.goal - d.week_sessions })}</div>
            <WeekDots start={d.week_start} days={d.week_days} />
            <small className="muted">{d.week_minutes > 0 && t("{m} min practised", { m: d.week_minutes })}{d.goal_weeks > 1 ? ` · ${t("{n} weeks in a row", { n: d.goal_weeks })}` : ""}</small>
            <div>{editGoal
              ? <span className="row gap"><select value={d.goal} onChange={(e) => { prefs({ weekly_goal: +e.target.value }); setEditGoal(false); }}>
                  {[1, 2, 3, 4, 5, 7, 10, 14].map((n) => <option key={n} value={n}>{t("{n} per week", { n })}</option>)}</select></span>
              : <button className="ghost small" onClick={() => setEditGoal(true)}>{t("Change goal")}</button>}</div>
          </div>
        </Card>
        <Card className="eng-card">
          <div className="level-chip">{t("Lv")} {d.level.level}</div>
          <div className="grow">
            <div className="big">{d.xp} XP</div>
            <div className="progress-bar"><span style={{ width: `${(100 * d.level.xp_into) / d.level.xp_needed}%` }} /></div>
            <small className="muted">{t("{n} XP to level {l}", { n: d.level.xp_needed - d.level.xp_into, l: d.level.level + 1 })}</small>
          </div>
        </Card>
      </div>

      <section>
        <h2>{t("Badges")} <small className="muted">{earned.length}/{d.badges.length}</small></h2>
        <div className="badge-grid">
          {[...earned, ...locked].map((b) => (
            <div key={b.key} className={`badge-tile${b.earned ? " earned" : ""}`} title={b.description}>
              <div className="badge-icon">{b.icon}</div>
              <strong>{t(b.title)}</strong>
              <small className="muted">{t(b.description)}</small>
              {b.earned_at && <small className="muted">{new Date(b.earned_at).toLocaleDateString()}</small>}
            </div>
          ))}
        </div>
      </section>

      <section>
        <div className="tabs small" style={{ maxWidth: 520, marginBottom: 12 }}>
          <button className={tab === "leaderboard" ? "active" : ""} onClick={() => setTab("leaderboard")}>🏆 {t("Leaderboard")}</button>
          <button className={tab === "challenges" ? "active" : ""} onClick={() => setTab("challenges")}>🏁 {t("Challenges")}</button>
          {isMgr && <button className={tab === "team" ? "active" : ""} onClick={() => setTab("team")}>👥 {t("Team habits")}</button>}
        </div>

        {tab === "leaderboard" && (
          <Card>
            <div className="row wrap gap" style={{ justifyContent: "space-between" }}>
              <div className="row gap">
                <select value={period} onChange={(e) => setPeriod(e.target.value)}>
                  <option value="week">{t("This week")}</option><option value="month">{t("This month")}</option><option value="all">{t("All time")}</option></select>
                <select value={scope} onChange={(e) => setScope(e.target.value)}>
                  <option value="team">{t("My team")}</option><option value="org">{t("Everyone")}</option></select>
              </div>
              <label className="switch-row">
                <input type="checkbox" checked={d.leaderboard_opt_in} onChange={(e) => prefs({ leaderboard_opt_in: e.target.checked })} />
                {t("Show me on leaderboards")}
              </label>
            </div>
            {!d.leaderboard_opt_in && <p className="muted"><small>{t("Leaderboards are opt-in: only people who switch this on are listed, and your manager's team view is not affected.")}</small></p>}
            {!lb ? <Loading /> : lb.rows.length === 0 ? <p className="muted">{t("Nobody has joined this leaderboard yet.")}</p> : (
              <table className="table lb">
                <thead><tr><th>#</th><th>{t("Name")}</th>{scope === "org" && <th>{t("Team")}</th>}<th>XP</th><th>{t("Roleplays")}</th><th>{t("Best")}</th><th>🔥</th><th>🏅</th></tr></thead>
                <tbody>{lb.rows.map((r) => (
                  <tr key={r.user_id} className={r.is_me ? "lb-me" : ""}>
                    <td>{r.rank <= 3 ? ["🥇", "🥈", "🥉"][r.rank - 1] : r.rank}</td><td>{r.name}{r.is_me && ` (${t("you")})`}</td>
                    {scope === "org" && <td>{r.team}</td>}<td><strong>{r.xp}</strong></td><td>{r.sessions}</td><td>{r.best_score ?? "—"}</td><td>{r.streak}</td><td>{r.badges}</td>
                  </tr>))}</tbody>
              </table>)}
            <p className="muted"><small>{t("XP: 10 per roleplay, plus up to 10 for the score and 5 for passing; 25 per badge.")}</small></p>
          </Card>
        )}

        {tab === "challenges" && (
          <div className="split">
            <div>
              {isMgr && <NewChallenge onCreated={(c) => { setOpen(c); loadChallenges(); }} categories={meta?.categories ?? {}} />}
              {!chs ? <Loading /> : chs.length === 0 ? <p className="muted">{t("No challenges right now.")}</p> : chs.map((c) => (
                <button key={c.id} className={`challenge-card${open?.id === c.id ? " active" : ""}`} onClick={() => openChallenge(c)}>
                  <div className="row gap wrap">
                    <Badge tone={c.status === "live" ? "good" : c.status === "upcoming" ? "lang" : ""}>{t(c.status)}</Badge>
                    {c.joined && <Badge tone="lang">✓ {t("Joined")}</Badge>}
                    {c.team ? <Badge>{c.team}</Badge> : <Badge>{t("Everyone")}</Badge>}
                  </div>
                  <strong>{c.title}</strong>
                  <small className="muted">{t(c.metric_label)}{c.target ? ` · ${t("target")} ${c.target}` : ""} · {t("ends")} {new Date(c.ends_at).toLocaleDateString()}</small>
                  <small className="muted">{t("{n} taking part", { n: c.participants })}{c.leader ? ` · ${t("leader")}: ${c.leader.name}` : ""}</small>
                </button>
              ))}
            </div>
            <Card>
              {!open ? <p className="muted">{t("Pick a challenge to see the standings.")}</p> : <>
                <h2>{open.title}</h2>
                {open.description && <p>{open.description}</p>}
                <p className="muted"><small>
                  {t(open.metric_label)}{open.target ? ` · ${t("target")} ${open.target}` : ""}
                  {open.scenario_title && <> · <Link to={`/scenario/${open.scenario_id}`}>{open.scenario_title}</Link></>}
                  {open.category_label && ` · ${open.category_label}`}
                  {" · "}{new Date(open.starts_at).toLocaleDateString()} – {new Date(open.ends_at).toLocaleDateString()}
                </small></p>
                <div className="row gap">
                  {open.status !== "ended" && <button className={open.joined ? "ghost" : ""} onClick={() => joinLeave(open)}>{open.joined ? t("Leave") : t("Join challenge")}</button>}
                  {open.can_edit && <button className="ghost danger" onClick={async () => { if (confirm(t("Delete this challenge?"))) { await api.del(`/engagement/challenges/${open.id}`); setOpen(null); setSp({}); loadChallenges(); } }}>{t("Delete")}</button>}
                </div>
                {(open.standings ?? []).length === 0 ? <p className="muted">{t("No one has joined yet.")}</p> : (
                  <table className="table lb">
                    <thead><tr><th>#</th><th>{t("Name")}</th><th>{t(open.metric_label)}</th><th>{t("Roleplays")}</th>{open.target && <th>{t("Target")}</th>}</tr></thead>
                    <tbody>{open.standings!.map((r) => (
                      <tr key={r.user_id} className={r.user_id === user?.id ? "lb-me" : ""}>
                        <td>{r.rank ? (r.rank <= 3 ? ["🥇", "🥈", "🥉"][r.rank - 1] : r.rank) : "—"}</td><td>{r.name}</td>
                        <td><strong>{fmtValue(open, r.value)}</strong></td><td>{r.sessions}</td>{open.target && <td>{r.reached ? "✅" : ""}</td>}
                      </tr>))}</tbody>
                  </table>)}
                {open.status === "ended" && open.leader && <p>👑 {t("Winner")}: <strong>{open.leader.name}</strong></p>}
              </>}
            </Card>
          </div>
        )}

        {tab === "team" && isMgr && (
          <Card>
            {!team ? <Loading /> : (
              <table className="table">
                <thead><tr><th>{t("Learner")}</th><th>🔥 {t("Streak")}</th><th>{t("This week")}</th><th>{t("Badges")}</th><th>{t("Last practised")}</th></tr></thead>
                <tbody>{team.map((r) => (
                  <tr key={r.user_id}>
                    <td>{r.name}</td><td>{r.streak} <small className="muted">({t("best")} {r.longest_streak})</small></td>
                    <td>{r.week_sessions}/{r.goal} {r.goal_met && "✅"}</td><td>{r.badges}</td>
                    <td>{r.last_active ? <span className={r.days_inactive! >= 7 ? "warn-text" : ""}>{r.days_inactive === 0 ? t("today") : t("{n} days ago", { n: r.days_inactive! })}</span> : <span className="warn-text">{t("never")}</span>}</td>
                  </tr>))}</tbody>
              </table>)}
            <p className="muted"><small>{t("Quietest learners first. This view covers your whole team whether or not they appear on leaderboards.")}</small></p>
          </Card>
        )}
      </section>
    </>
  );
}

function NewChallenge({ onCreated, categories }: { onCreated: (c: ChallengeT) => void; categories: Record<string, string> }) {
  const t = useT();
  const [show, setShow] = useState(false);
  const [scns, setScns] = useState<Scenario[]>([]);
  const inWeek = new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 10);
  const [f, setF] = useState({ title: "", description: "", metric: "sessions", target: "", scenario_id: "", category: "", ends: inWeek });
  const [err, setErr] = useState("");
  useEffect(() => { if (show && !scns.length) api.get<Scenario[]>("/scenarios").then(setScns); }, [show]);
  if (!show) return <button className="ghost" style={{ marginBottom: 12 }} onClick={() => setShow(true)}>＋ {t("New challenge")}</button>;
  const submit = async () => {
    setErr("");
    try {
      const c = await api.post<ChallengeT>("/engagement/challenges", {
        title: f.title, description: f.description, metric: f.metric, target: f.target ? +f.target : null,
        scenario_id: f.scenario_id || null, category: f.category || null, ends_at: new Date(f.ends + "T23:59:59").toISOString(),
      });
      setShow(false); onCreated(c);
    } catch (e) { setErr((e as Error).message); }
  };
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  return (
    <Card className="new-challenge">
      <h3>{t("New challenge")}</h3>
      <div className="form-grid">
        <label className="full">{t("Title")}<input value={f.title} onChange={set("title")} placeholder={t("e.g. Objection-handling week")} /></label>
        <label className="full">{t("Description")}<input value={f.description} onChange={set("description")} /></label>
        <label>{t("Winner is")}<select value={f.metric} onChange={set("metric")}>
          <option value="sessions">{t("Most roleplays")}</option><option value="xp">{t("Most XP")}</option>
          <option value="best_score">{t("Best single score")}</option><option value="avg_score">{t("Best average score")}</option></select></label>
        <label>{t("Target (optional)")}<input type="number" min={1} value={f.target} onChange={set("target")} /></label>
        <label>{t("Ends on")}<input type="date" value={f.ends} onChange={set("ends")} /></label>
        <label>{t("Only scenario")}<select value={f.scenario_id} onChange={set("scenario_id")}><option value="">{t("Any")}</option>
          {scns.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}</select></label>
        <label>{t("Only category")}<select value={f.category} onChange={set("category")}><option value="">{t("Any")}</option>
          {Object.entries(categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
      </div>
      {err && <p className="error">{err}</p>}
      <div className="row gap" style={{ marginTop: 10 }}>
        <button onClick={submit} disabled={f.title.trim().length < 3}>{t("Create & notify team")}</button>
        <button className="ghost" onClick={() => setShow(false)}>{t("Cancel")}</button>
      </div>
    </Card>
  );
}
