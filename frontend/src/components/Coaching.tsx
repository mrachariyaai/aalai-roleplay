import { FormEvent, useState } from "react";
import { api } from "../api";
import { useT } from "../i18n";
import { Badge, Card } from "./ui";

export interface ReviewComment { id: string; turn_id: number | null; kind: "comment" | "praise" | "improve"; body: string; created_at: string;
  author: { id: string; name: string; role: string } }
export interface Review { reviewer: { id: string; name: string }; ai_score: number | null; adjusted_score: number | null; reason: string;
  summary: string; created_at: string; updated_at: string }
export interface ReviewData { review: Review | null; comments: ReviewComment[]; can_review: boolean }

export const KIND_ICON: Record<string, string> = { comment: "💬", praise: "👏", improve: "🛠️" };

export function CommentThread({ items, me, onDelete }: { items: ReviewComment[]; me?: string; onDelete: (c: ReviewComment) => void }) {
  const t = useT();
  if (!items.length) return null;
  return (
    <div className="thread">{items.map((c) => (
      <div key={c.id} className={`comment ${c.kind}`}>
        <small><b>{KIND_ICON[c.kind]} {c.author.name}</b> · {t(c.author.role)} · {new Date(c.created_at).toLocaleString()}
          {c.author.id === me && <button className="link small" onClick={() => onDelete(c)}>{t("Delete")}</button>}</small>
        <p>{c.body}</p>
      </div>))}
    </div>
  );
}

export function CommentBox({ onSend, canKind, autoFocus, onCancel }: {
  onSend: (body: string, kind: string) => Promise<void>; canKind: boolean; autoFocus?: boolean; onCancel?: () => void }) {
  const t = useT();
  const [body, setBody] = useState("");
  const [kind, setKind] = useState("comment");
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!body.trim()) return;
    setBusy(true);
    try { await onSend(body.trim(), kind); setBody(""); } finally { setBusy(false); }
  };
  return (
    <form className="comment-box" onSubmit={submit}>
      <textarea rows={2} autoFocus={autoFocus} value={body} onChange={(e) => setBody(e.target.value)} placeholder={t("Write a comment…")} maxLength={2000} />
      <div className="row gap">
        {canKind && (["comment", "praise", "improve"] as const).map((k) => (
          <label key={k} className={`chip ${kind === k ? "on" : ""}`}><input type="radio" checked={kind === k} onChange={() => setKind(k)} />{KIND_ICON[k]} {t(k === "comment" ? "Comment" : k === "praise" ? "Praise" : "To improve")}</label>))}
        <span className="grow" />
        {onCancel && <button type="button" className="link" onClick={onCancel}>{t("Cancel")}</button>}
        <button className="primary small" disabled={busy || !body.trim()}>{t("Post")}</button>
      </div>
    </form>
  );
}

export function ReviewPanel({ sessionId, data, aiScore, onSaved }: { sessionId: string; data: ReviewData; aiScore: number; onSaved: () => void }) {
  const t = useT();
  const r = data.review;
  const base = r?.ai_score ?? aiScore;
  const [score, setScore] = useState<string>(r?.adjusted_score != null ? String(r.adjusted_score) : "");
  const [reason, setReason] = useState(r?.reason ?? "");
  const [summary, setSummary] = useState(r?.summary ?? "");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const changed = score !== "" && Math.round(+score * 10) !== Math.round(base * 10);
  const save = async (e: FormEvent) => {
    e.preventDefault(); setErr(""); setBusy(true);
    try {
      await api.put(`/sessions/${sessionId}/review`, { summary, reason, adjusted_score: score === "" ? null : +score });
      onSaved();
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  };
  return (
    <Card className="review-panel">
      <h3>🧑‍🏫 {t("Coach review")} {r && <Badge tone="good">{t("Reviewed")}</Badge>}</h3>
      <form onSubmit={save} className="stack">
        <label>{t("Feedback for the learner")}<textarea rows={3} value={summary} onChange={(e) => setSummary(e.target.value)} maxLength={4000}
          placeholder={t("What went well, what to work on next…")} /></label>
        <div className="row gap wrap">
          <label>{t("AI score")}<input value={Math.round(base)} disabled style={{ width: "5rem" }} /></label>
          <label>{t("Your score (optional)")}<input type="number" min={0} max={100} step={1} value={score} onChange={(e) => setScore(e.target.value)} style={{ width: "7rem" }} placeholder={String(Math.round(base))} /></label>
          {changed && <label className="grow">{t("Reason for changing the score")}<input value={reason} onChange={(e) => setReason(e.target.value)} required maxLength={1000} /></label>}
        </div>
        {err && <div className="error">{err}</div>}
        <div className="row gap"><button className="primary" disabled={busy}>{r ? t("Update review") : t("Sign off review")}</button>
          {score !== "" && <button type="button" className="link" onClick={() => { setScore(""); setReason(""); }}>{t("Use AI score")}</button>}</div>
      </form>
    </Card>
  );
}

export function ReviewBanner({ r }: { r: Review }) {
  const t = useT();
  return (
    <div className="banner review-banner">
      <div>🧑‍🏫 <b>{t("Reviewed by {name}", { name: r.reviewer.name })}</b>
        {r.adjusted_score != null && r.ai_score != null && <> · {t("score adjusted from {a} to {b}", { a: Math.round(r.ai_score), b: Math.round(r.adjusted_score) })}{r.reason && <> — <i>{r.reason}</i></>}</>}
        {r.summary && <p>{r.summary}</p>}
      </div>
    </div>
  );
}
