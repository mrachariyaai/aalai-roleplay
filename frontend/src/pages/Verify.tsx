import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { ApiError, Certificate } from "../api";
import { Loading } from "../components/ui";

/** Public certificate verification — no sign-in needed. */
export default function Verify() {
  const { code } = useParams();
  const [c, setC] = useState<Certificate | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    fetch(`/api/v1/certificates/verify/${encodeURIComponent(code ?? "")}`)
      .then(async (r) => { const j = await r.json(); if (!r.ok) throw new ApiError(r.status, j.code, j.message); setC(j.data); })
      .catch((e) => setErr(e.message || "Verification failed"));
  }, [code]);

  return (
    <div className="verify-page">
      <div className="logo big">aalai<span>roleplay</span></div>
      {!c && !err && <Loading />}
      {err && <div className="verify-card bad"><h1>✗ Not verified</h1><p>{err}</p><p className="muted">Code: <code>{code}</code></p></div>}
      {c && (
        <div className={`verify-card ${c.status === "valid" ? "good" : "bad"}`}>
          <h1>{c.status === "valid" ? "✓ Valid certificate" : "✗ This certificate has been revoked"}</h1>
          <p className="muted">Issued by {c.issuer}</p>
          <h2>{c.learner_name}</h2>
          <p>passed the AI roleplay simulation</p>
          <h3>{c.scenario_title}</h3>
          <p><b>Score {Math.round(c.score)}/100</b> · Level {c.level} · pass mark {c.pass_mark}</p>
          <p className="muted">Issued {new Date(c.updated_at).toLocaleDateString()} · <code>{c.code}</code></p>
        </div>
      )}
    </div>
  );
}
