import { ReactNode } from "react";

export const scoreColor = (s: number | null | undefined) =>
  s == null ? "var(--muted)" : s >= 75 ? "var(--good)" : s >= 50 ? "var(--warn)" : "var(--bad)";

export function ScoreRing({ score, size = 120, label = "Score" }: { score: number | null; size?: number; label?: string }) {
  const r = size / 2 - 8, c = 2 * Math.PI * r, v = Math.max(0, Math.min(100, score ?? 0));
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={`${label} ${score ?? "-"}`}>
      <circle cx={size / 2} cy={size / 2} r={r} stroke="var(--line)" strokeWidth="8" fill="none" />
      <circle cx={size / 2} cy={size / 2} r={r} stroke={scoreColor(score)} strokeWidth="8" fill="none"
        strokeDasharray={c} strokeDashoffset={c * (1 - v / 100)} strokeLinecap="round"
        transform={`rotate(-90 ${size / 2} ${size / 2})`} />
      <text x="50%" y="48%" textAnchor="middle" fontSize={size / 4} fontWeight="700" fill="var(--text)">{score == null ? "–" : Math.round(score)}</text>
      <text x="50%" y="66%" textAnchor="middle" fontSize={size / 10} fill="var(--muted)">{label}</text>
    </svg>
  );
}

export function Bar({ value, max = 10, label, suffix }: { value: number | null; max?: number; label: string; suffix?: string }) {
  const pct = value == null ? 0 : (value / max) * 100;
  return (
    <div className="bar">
      <div className="bar-head"><span>{label}</span><b>{value == null ? "–" : `${value}${suffix ?? `/${max}`}`}</b></div>
      <div className="bar-track"><div className="bar-fill" style={{ width: `${pct}%`, background: scoreColor(pct) }} /></div>
    </div>
  );
}

export function TrendChart({ points }: { points: { score: number | null; date: string; scenario?: string }[] }) {
  const pts = points.filter((p) => p.score != null) as { score: number; date: string; scenario?: string }[];
  if (pts.length < 2) return <p className="muted">Complete at least two sessions to see your trend.</p>;
  const W = 600, H = 180, P = 24;
  const x = (i: number) => P + (i * (W - 2 * P)) / (pts.length - 1);
  const y = (s: number) => H - P - (s / 100) * (H - 2 * P);
  const d = pts.map((p, i) => `${i ? "L" : "M"}${x(i)},${y(p.score)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="trend" role="img" aria-label="Score trend">
      {[0, 50, 100].map((g) => <g key={g}><line x1={P} x2={W - P} y1={y(g)} y2={y(g)} stroke="var(--line)" /><text x={2} y={y(g) + 4} fontSize="10" fill="var(--muted)">{g}</text></g>)}
      <path d={d} fill="none" stroke="var(--brand)" strokeWidth="2.5" />
      {pts.map((p, i) => <circle key={i} cx={x(i)} cy={y(p.score)} r="4" fill="var(--brand)"><title>{`${p.scenario ?? ""} — ${p.score}`}</title></circle>)}
    </svg>
  );
}

export const Card = ({ children, className = "" }: { children: ReactNode; className?: string }) =>
  <div className={`card ${className}`}>{children}</div>;

export const Stat = ({ label, value }: { label: string; value: ReactNode }) =>
  <div className="stat"><div className="stat-value">{value ?? "–"}</div><div className="stat-label">{label}</div></div>;

export const Badge = ({ children, tone = "" }: { children: ReactNode; tone?: string }) =>
  <span className={`badge ${tone}`}>{children}</span>;

export const Loading = () => <div className="loading">Loading…</div>;

export const MOOD_EMOJI: Record<string, string> = {
  hostile: "😠", frustrated: "😤", skeptical: "🤨", neutral: "😐", curious: "🤔", interested: "🙂", convinced: "😄",
};
