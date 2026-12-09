// Single sign-on helpers. Inside an iframe (e.g. a SCORM package in an LMS) identity providers refuse to
// render, so sign-in runs in a popup that hands the session back with postMessage (same origin only).
import { User } from "./api";

export interface SsoProvider { id: string; label: string; type?: "oidc" | "saml"; start_url?: string }
export interface SsoResult { token: string; user: User; next: string }

export const inIframe = () => { try { return window.self !== window.top; } catch { return true; } };

/** OIDC and SAML providers start at different endpoints; the server tells us which. */
export function startUrl(provider: SsoProvider, next: string, popup = false) {
  const q = new URLSearchParams({ next });
  if (popup) q.set("popup", "true");
  return `${provider.start_url ?? `/api/v1/auth/sso/${encodeURIComponent(provider.id)}/start`}?${q}`;
}

/** Open sign-in in a popup; resolves when the popup reports back (or rejects if it is closed). */
export function popupSignIn(provider: SsoProvider, next: string): Promise<SsoResult> {
  const w = window.open(startUrl(provider, next, true), "aalai_sso", "width=520,height=680");
  if (!w) return Promise.reject(new Error("Please allow pop-ups to sign in."));
  return new Promise((resolve, reject) => {
    const onMsg = (e: MessageEvent) => {
      if (e.origin !== location.origin || e.source !== w || e.data?.type !== "aalai:sso") return;
      cleanup();
      e.data.error ? reject(new Error(e.data.error)) : resolve(e.data.result);
    };
    const timer = window.setInterval(() => { if (w.closed) { cleanup(); reject(new Error("Sign-in window was closed.")); } }, 500);
    const cleanup = () => { window.removeEventListener("message", onMsg); window.clearInterval(timer); };
    window.addEventListener("message", onMsg);
  });
}
