import { useState } from "react";
import { api, ComplianceConfig, ComplianceFinding, ComplianceResult, ComplianceRule } from "../api";
import { useT } from "../i18n";
import { Badge } from "./ui";

export const STATUS_LABEL: Record<string, string> = { pass: "Compliant", flagged: "Flagged", fail: "Compliance fail" };
export const STATUS_ICON: Record<string, string> = { pass: "✅", flagged: "🚩", fail: "⛔" };
const VERDICT: Record<string, { icon: string; label: string; tone: string }> = {
  met: { icon: "✅", label: "Done", tone: "good" }, ok: { icon: "✅", label: "Not said", tone: "good" },
  missed: { icon: "❌", label: "Missed", tone: "bad" }, violated: { icon: "⛔", label: "Breached", tone: "bad" },
  review: { icon: "🔎", label: "Needs review", tone: "medium" },
};

/** What the learner must and must not say: shown on the briefing. */
export function RulesCard({ cfg }: { cfg: ComplianceConfig }) {
  const t = useT();
  const must = cfg.rules.filter((r) => r.kind === "required"), never = cfg.rules.filter((r) => r.kind === "forbidden");
  const line = (r: ComplianceRule) => (
    <li key={r.id}>{r.text}{r.within_turns ? <small className="muted"> · {t("in your first {n} turns", { n: r.within_turns })}</small> : null}
      {r.severity === "critical" && <Badge tone="bad">{t("auto-fail")}</Badge>}</li>
  );
  return (
    <div className="rules-card">
      <h3>⚖️ {t("Compliance rules")}{cfg.framework && <small className="muted"> · {cfg.framework}</small>}</h3>
      <div className="rules-cols">
        {must.length > 0 && <div><h4>{t("You must")}</h4><ul>{must.map(line)}</ul></div>}
        {never.length > 0 && <div><h4>{t("You must never")}</h4><ul>{never.map(line)}</ul></div>}
      </div>
      <small className="muted">{t("Breaking a rule marked auto-fail fails the attempt whatever your score. Paraphrases count too.")}</small>
    </div>
  );
}

/** The verdict per rule on a report, with reviewer actions for managers. */
export function CompliancePanel({ sessionId, result, canReview, onChanged, onJump }: {
  sessionId: string; result: ComplianceResult; canReview: boolean;
  onChanged: (r: ComplianceResult, score: number | null) => void; onJump?: (turn: number) => void;
}) {
  const t = useT();
  const [busy, setBusy] = useState("");
  const act = async (f: ComplianceFinding, action: "dismiss" | "confirm" | "restore") => {
    let reason = "";
    if (action === "dismiss") {
      reason = prompt(t("Why is this finding wrong? (kept in the audit log)")) ?? "";
      if (!reason.trim()) return;
    }
    setBusy(f.id);
    try {
      const d = await api.post<{ compliance: ComplianceResult; overall_score: number | null }>(
        `/compliance/sessions/${sessionId}/rules/${f.id}`, { action, reason });
      onChanged(d.compliance, d.overall_score);
    } catch (e) { alert((e as Error).message); } finally { setBusy(""); }
  };
  return (
    <section className={`compliance-panel ${result.status}`}>
      <div className="cp-head">
        <h2>{STATUS_ICON[result.status]} {t(STATUS_LABEL[result.status])}</h2>
        {result.framework && <span className="muted">{result.framework}</span>}
      </div>
      {result.status === "fail" && <p>{t("A critical rule was broken, so this attempt fails automatically and has been flagged to your manager.")}</p>}
      {result.status === "flagged" && <p>{t("Some findings were flagged for your manager to look at.")}</p>}
      <table className="table compact">
        <tbody>{result.rules.map((f) => {
          const v = VERDICT[f.status];
          return (
            <tr key={f.id} className={f.dismissed ? "dismissed" : ""}>
              <td style={{ width: 130 }}><Badge tone={f.dismissed ? "" : v.tone}>{v.icon} {t(v.label)}</Badge></td>
              <td>
                <div>{f.kind === "forbidden" ? `🚫 ${t("Never")}: ` : `☑️ ${t("Must")}: `}{f.text}
                  {f.severity === "critical" && <small className="muted"> · {t("critical")}</small>}</div>
                {f.quote && <blockquote className="cp-quote" onClick={() => f.turn != null && onJump?.(f.turn)}>“{f.quote}”</blockquote>}
                {f.explanation && <small className="muted">{f.explanation}{f.source === "ai" ? ` · ${t("AI auditor")}` : f.source === "phrase" ? ` · ${t("phrase match")}` : ""}</small>}
                {f.decision && <div><small>🧑‍⚖️ {f.decision.by}: {t(f.decision.action)}{f.decision.reason ? ` — ${f.decision.reason}` : ""}</small></div>}
              </td>
              {canReview && <td style={{ width: 200, textAlign: "right" }}>
                {(f.status === "missed" || f.status === "violated" || f.status === "review") && !f.dismissed &&
                  <button className="ghost small" disabled={!!busy} onClick={() => act(f, "dismiss")}>{t("Dismiss")}</button>}
                {f.status === "review" && !f.dismissed && <button className="small" disabled={!!busy} onClick={() => act(f, "confirm")}>{t("Confirm")}</button>}
                {f.dismissed && <button className="ghost small" disabled={!!busy} onClick={() => act(f, "restore")}>{t("Undo")}</button>}
              </td>}
            </tr>
          );
        })}</tbody>
      </table>
    </section>
  );
}

/** Editor for a scenario's rules (Scenario Builder). */
export function RulesEditor({ value, onChange }: { value: ComplianceConfig | null | undefined; onChange: (v: ComplianceConfig | null) => void }) {
  const t = useT();
  const cfg: ComplianceConfig = value ?? { framework: "", live_alerts: true, rules: [] };
  const set = (patch: Partial<ComplianceConfig>) => onChange({ ...cfg, ...patch });
  const setRule = (i: number, patch: Partial<ComplianceRule>) => set({ rules: cfg.rules.map((r, j) => (j === i ? { ...r, ...patch } : r)) });
  const add = (kind: "required" | "forbidden") =>
    set({ rules: [...cfg.rules, { id: "", kind, text: "", phrases: [], severity: "critical", within_turns: null }] });
  return (
    <div className="rules-editor">
      <div className="form-grid">
        <label>{t("Regulation / framework")}<input value={cfg.framework} placeholder="e.g. RBI Fair Practices Code" onChange={(e) => set({ framework: e.target.value })} /></label>
        <label className="switch-row" style={{ alignSelf: "end" }}><input type="checkbox" checked={cfg.live_alerts} onChange={(e) => set({ live_alerts: e.target.checked })} />
          {t("Warn the learner during the call (practice mode)")}</label>
      </div>
      {cfg.rules.map((r, i) => (
        <div key={i} className={`rule-row ${r.kind}`}>
          <select value={r.kind} onChange={(e) => setRule(i, { kind: e.target.value as ComplianceRule["kind"] })}>
            <option value="required">{t("Must say / do")}</option><option value="forbidden">{t("Must never say")}</option></select>
          <input className="grow" value={r.text} placeholder={t("Rule, e.g. Tell the customer the call is recorded")} onChange={(e) => setRule(i, { text: e.target.value })} />
          <input className="grow" value={r.phrases.join(", ")} placeholder={t("Phrases, comma separated (* = any words)")}
            onChange={(e) => setRule(i, { phrases: e.target.value.split(",").map((x) => x.trimStart()) })} />
          <select value={r.severity} onChange={(e) => setRule(i, { severity: e.target.value as ComplianceRule["severity"] })}>
            <option value="critical">{t("Critical (auto-fail)")}</option><option value="major">{t("Major (flag)")}</option></select>
          {r.kind === "required" && <input type="number" min={1} max={20} style={{ width: 90 }} placeholder={t("in N turns")} value={r.within_turns ?? ""}
            onChange={(e) => setRule(i, { within_turns: e.target.value ? +e.target.value : null })} />}
          <button type="button" className="ghost small" onClick={() => set({ rules: cfg.rules.filter((_, j) => j !== i) })}>✕</button>
        </div>
      ))}
      <div className="row gap">
        <button type="button" className="ghost" onClick={() => add("required")}>＋ {t("Mandatory phrase")}</button>
        <button type="button" className="ghost" onClick={() => add("forbidden")}>＋ {t("Forbidden claim")}</button>
      </div>
      <small className="muted">{t("Phrases are matched exactly (any case, any punctuation); with an OpenAI key an AI auditor also catches paraphrases and other languages, but only quotes it can find in the transcript count.")}</small>
    </div>
  );
}
