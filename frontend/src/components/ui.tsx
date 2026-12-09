import { useT } from "../i18n";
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

const LEVEL_TONE: Record<string, string> = { Expert: "good", Advanced: "good", Proficient: "medium", Developing: "hard", Beginner: "hard" };
export function LevelBadge({ level }: { level: string | null | undefined }) {
  const t = useT();
  if (!level) return null;
  return <span className={`badge level ${LEVEL_TONE[level] ?? ""}`}>🏅 {t(level)}</span>;
}

export function Delta({ value }: { value: number | null | undefined }) {
  if (value == null) return null;
  const v = Math.round(value * 10) / 10;
  const cls = v > 0 ? "up" : v < 0 ? "down" : "flat";
  return <span className={`delta ${cls}`}>{v > 0 ? "▲" : v < 0 ? "▼" : "•"} {Math.abs(v)}</span>;
}

export function Heatmap({ rows, columns }: {
  rows: { id: string; name: string; values: Record<string, number | null> }[]; columns: { key: string; label: string }[];
}) {
  const t = useT();
  if (!rows.length) return <p className="muted">{t("No completed sessions yet.")}</p>;
  return (
    <div className="heatmap-wrap">
      <table className="heatmap">
        <thead><tr><th />{columns.map((c) => <th key={c.key}><span>{c.label}</span></th>)}</tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.id}><th>{r.name}</th>{columns.map((c) => {
            const v = r.values[c.key];
            return <td key={c.key} style={{ background: heat(v) }} title={`${r.name} · ${c.label}: ${v ?? "–"}`}>{v == null ? "" : Math.round(v)}</td>;
          })}</tr>))}</tbody>
      </table>
    </div>
  );
}
const heat = (v: number | null | undefined) =>
  v == null ? "transparent" : v >= 75 ? "var(--good-bg)" : v >= 60 ? "var(--ok-bg)" : v >= 40 ? "var(--warn-bg)" : "var(--bad-bg)";

/** Strip quote marks the model sometimes wraps evidence in, so the UI can add its own. */
export const unq = (s: string) => s.trim().replace(/^["“”'‘’]+|["“”'‘’]+$/g, "");
