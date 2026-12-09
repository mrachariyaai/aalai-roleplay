import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api";
import { useApp } from "../context";
import { SsoResult } from "../sso";

/** Landing page after the identity provider: trade the one-time ticket for a session. */
export default function SsoCallback() {
  const { login } = useApp();
  const nav = useNavigate();
  const [err, setErr] = useState("");
  const ran = useRef(false);

  useEffect(() => {
    if (ran.current) return;  // the ticket is single-use: never exchange twice (React StrictMode)
    ran.current = true;
    const q = new URLSearchParams(location.search);
    const ticket = new URLSearchParams(location.hash.slice(1)).get("ticket");
    history.replaceState(null, "", location.pathname + (q.get("popup") ? "?popup=1" : ""));  // drop the ticket from the URL
    const popup = q.get("popup") === "1" && window.opener && !window.opener.closed;
    const report = (msg: { result?: SsoResult; error?: string }) => {
      window.opener.postMessage({ type: "aalai:sso", ...msg }, location.origin);
      window.close();
    };
    if (q.get("sso_error") || !ticket) {
      const m = q.get("message") || "Sign-in failed. Please try again.";
      if (popup) return report({ error: m });
      return setErr(m);
    }
    api.post<SsoResult>("/auth/sso/exchange", { ticket })
      .then((r) => {
        if (popup) return report({ result: r });
        login(r.token, r.user);
        nav(r.next || "/", { replace: true });
      })
      .catch((e) => (popup ? report({ error: e.message }) : setErr(e.message)));
  }, [login, nav]);

  return (
    <div className="verify-page">
      <div className="logo big">aalai<span>roleplay</span></div>
      {err ? (
        <div className="verify-card bad"><h1>Sign-in failed</h1><p>{err}</p><Link className="button primary" to="/">Back to sign in</Link></div>
      ) : <div className="loading">Signing you in…</div>}
    </div>
  );
}
