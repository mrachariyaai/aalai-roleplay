import { FormEvent, useEffect, useState } from "react";
import { api, User } from "../api";
import { useT } from "../i18n";
import { useApp } from "../context";
import { Badge, Card, Loading } from "../components/ui";

interface Token { id: string; name: string; prefix: string; created_at: string; last_used_at: string | null; revoked: boolean; token?: string }
interface Overview {
  password_login: boolean;
  oidc: { id: string; label: string; issuer: string; redirect_uri: string }[];
  saml: { id: string; label: string; entity_id: string; metadata_url: string; acs_url: string; idp_initiated: boolean }[];
  scim: { base_url: string; tokens: Token[]; admin_groups: string[]; manager_groups: string[]; default_team: string;
          users: number; groups: { name: string; members: number }[] };
}
type Person = User & { active: boolean; scim_managed: boolean };

function Copy({ value }: { value: string }) {
  const t = useT();
  const [done, setDone] = useState(false);
  return (
    <span className="copy-field"><code>{value}</code>
      <button type="button" className="link small" onClick={async () => { await navigator.clipboard.writeText(value); setDone(true); setTimeout(() => setDone(false), 1500); }}>
        {done ? "✓" : t("Copy")}</button></span>
  );
}

const when = (s: string | null) => (s ? new Date(s).toLocaleString() : "—");

export default function Identity() {
  const t = useT();
  const { user: me } = useApp();
  const [ov, setOv] = useState<Overview | null>(null);
  const [people, setPeople] = useState<Person[]>([]);
  const [name, setName] = useState("");
  const [fresh, setFresh] = useState<Token | null>(null);
  const [msg, setMsg] = useState("");

  const load = () => {
    api.get<Overview>("/admin/identity").then(setOv).catch((e) => setMsg((e as Error).message));
    api.get<Person[]>("/auth/users").then(setPeople);
  };
  useEffect(load, []);
  if (!ov) return msg ? <div className="error">{msg}</div> : <Loading />;

  const create = async (e: FormEvent) => {
    e.preventDefault(); setMsg("");
    try { setFresh(await api.post<Token>("/admin/identity/scim-tokens", { name })); setName(""); load(); }
    catch (x) { setMsg((x as Error).message); }
  };
  const revoke = async (tk: Token) => {
    if (!confirm(t("Revoke token \"{name}\"? Provisioning with it stops immediately.", { name: tk.name }))) return;
    await api.del(`/admin/identity/scim-tokens/${tk.id}`); load();
  };
  const setActive = async (p: Person, active: boolean) => {
    setMsg("");
    try { await api.patch(`/auth/users/${p.id}`, { active }); load(); } catch (x) { setMsg((x as Error).message); }
  };

  return (
    <>
      <header className="page-head"><div><h1>{t("Identity & provisioning")}</h1>
        <p className="muted">{t("Single sign-on (OIDC, SAML 2.0) and automatic user provisioning (SCIM 2.0) from your identity provider.")}</p></div>
        <Badge tone={ov.password_login ? "medium" : "good"}>{ov.password_login ? t("Password sign-in on") : t("SSO only")}</Badge></header>
      {msg && <div className="error">{msg}</div>}

      <div className="two-col">
        <Card>
          <h3>🔑 {t("Single sign-on")}</h3>
          {ov.oidc.length + ov.saml.length === 0 && <p className="muted"><small>{t("No identity providers configured. Set SSO_PROVIDERS (OpenID Connect) or SAML_PROVIDERS on the server.")}</small></p>}
          {ov.oidc.map((p) => (
            <div key={p.id} className="idp"><b>{p.label}</b> <Badge>OIDC</Badge>
              <label>{t("Redirect URI")}<Copy value={p.redirect_uri} /></label></div>))}
          {ov.saml.map((p) => (
            <div key={p.id} className="idp"><b>{p.label}</b> <Badge>SAML 2.0</Badge> {p.idp_initiated && <Badge tone="medium">{t("IdP-initiated allowed")}</Badge>}
              <label>{t("SP entity ID / Audience")}<Copy value={p.entity_id} /></label>
              <label>{t("ACS (reply) URL")}<Copy value={p.acs_url} /></label>
              <label>{t("SP metadata")}<Copy value={p.metadata_url} /></label></div>))}
        </Card>
        <Card>
          <h3>🔄 SCIM 2.0 {t("provisioning")}</h3>
          <label>{t("SCIM base URL (tenant URL)")}<Copy value={ov.scim.base_url} /></label>
          <p className="muted"><small>{t("{u} provisioned users · {g} groups", { u: ov.scim.users, g: ov.scim.groups.length })}.{" "}
            {ov.scim.admin_groups.length + ov.scim.manager_groups.length > 0
              ? t("Roles follow groups: admins = {a}; managers = {m}.", { a: ov.scim.admin_groups.join(", ") || "—", m: ov.scim.manager_groups.join(", ") || "—" })
              : t("Set SCIM_ADMIN_GROUPS / SCIM_MANAGER_GROUPS to assign roles from pushed groups.")}</small></p>
          {fresh?.token && (
            <div className="banner warn"><div><b>{t("Copy this token now — it will not be shown again.")}</b><Copy value={fresh.token} /></div>
              <button className="link" onClick={() => setFresh(null)}>✕</button></div>)}
          <form className="row gap" onSubmit={create} style={{ marginTop: ".6rem" }}>
            <input placeholder={t("Token name, e.g. Okta")} value={name} onChange={(e) => setName(e.target.value)} required maxLength={80} />
            <button className="primary" style={{ whiteSpace: "nowrap" }}>{t("Create token")}</button>
          </form>
          <table className="table compact"><thead><tr><th>{t("Name")}</th><th>{t("Token")}</th><th>{t("Last used")}</th><th /></tr></thead>
            <tbody>{ov.scim.tokens.map((tk) => (
              <tr key={tk.id} className={tk.revoked ? "muted" : ""}><td>{tk.name}</td><td><code>{tk.prefix}…</code></td><td><small>{when(tk.last_used_at)}</small></td>
                <td>{tk.revoked ? <Badge>{t("Revoked")}</Badge> : <button className="link" onClick={() => revoke(tk)}>{t("Revoke")}</button>}</td></tr>))}
            </tbody></table>
          {ov.scim.groups.length > 0 && <p><small className="muted">{t("Groups")}: {ov.scim.groups.map((g) => `${g.name} (${g.members})`).join(" · ")}</small></p>}
        </Card>
      </div>

      <Card>
        <h3>👥 {t("People")}</h3>
        <table className="table compact"><thead><tr><th>{t("Name")}</th><th>{t("Email")}</th><th>{t("Role")}</th><th>{t("Team")}</th><th>{t("Status")}</th><th /></tr></thead>
          <tbody>{people.map((p) => (
            <tr key={p.id}><td>{p.name} {p.scim_managed && <Badge>SCIM</Badge>}</td><td>{p.email}</td><td>{t(p.role)}</td><td>{p.team}</td>
              <td>{p.active ? <Badge tone="good">{t("Active")}</Badge> : <Badge tone="hard">{t("Deactivated")}</Badge>}</td>
              <td>{p.id !== me?.id && <button className="link" title={p.scim_managed ? t("Managed by your identity provider: the next sync may change this.") : ""}
                onClick={() => setActive(p, !p.active)}>{p.active ? t("Deactivate") : t("Reactivate")}</button>}</td></tr>))}
          </tbody></table>
      </Card>
    </>
  );
}
