import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useApp } from "../context";
import { useT } from "../i18n";
import { Badge, Card, Loading } from "../components/ui";
import PersonaAvatar, { AVATAR_MOODS, avatarUrl } from "../components/PersonaAvatar";

export type Persona = {
  id: string; name: string; role: string; archetype: string; personality: string; background: string;
  hidden_goals: string; voice_speaker: string; voice_pace: number; appearance: string; curveballs: string[];
  team: string | null; avatar_status: "none" | "generating" | "ready" | "failed"; avatar_error: string;
  avatar_version: number; avatar_moods: string[]; can_edit: boolean; created_at: string;
};
type Draft = Omit<Persona, "id" | "avatar_status" | "avatar_error" | "avatar_version" | "avatar_moods" | "can_edit" | "created_at"> & { id?: string };

const EMPTY: Draft = { name: "", role: "", archetype: "", personality: "", background: "", hidden_goals: "",
  voice_speaker: "priya", voice_pace: 1, appearance: "", curveballs: [], team: null };

export default function Personas() {
  const t = useT();
  const { meta } = useApp();
  const [rows, setRows] = useState<Persona[] | null>(null);
  const [sel, setSel] = useState<Persona | null>(null);
  const [d, setD] = useState<Draft>(EMPTY);
  const [ball, setBall] = useState("");
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState("");
  const file = useRef<HTMLInputElement>(null);

  const load = () => api.get<Persona[]>("/personas").then((r) => { setRows(r); return r; });
  useEffect(() => { load(); }, []);
  const open = (p: Persona | null) => { setSel(p); setD(p ? { ...p } : EMPTY); setMsg(""); };
  const replace = (p: Persona) => { setSel(p); setRows((r) => r && (r.some((x) => x.id === p.id) ? r.map((x) => (x.id === p.id ? p : x)) : [p, ...r])); };

  // While avatars are being generated, poll until the job finishes.
  useEffect(() => {
    if (sel?.avatar_status !== "generating") return;
    const h = window.setInterval(async () => {
      const p = await api.get<Persona>(`/personas/${sel.id}`);
      if (p.avatar_status !== "generating") {
        replace(p);
        setMsg(p.avatar_status === "ready" ? t("Avatar ready — {n} expressions.", { n: p.avatar_moods.length }) : p.avatar_error);
      }
    }, 3000);
    return () => window.clearInterval(h);
  }, [sel?.id, sel?.avatar_status]);

  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setD((x) => ({ ...x, [k]: v }));
  const save = async () => {
    setBusy("save"); setMsg("");
    try {
      const body = { ...d, id: undefined };
      const p = d.id ? await api.put<Persona>(`/personas/${d.id}`, body) : await api.post<Persona>("/personas", body);
      replace(p); setD({ ...p }); setMsg(t("Saved."));
    } catch (e) { setMsg((e as Error).message); } finally { setBusy(""); }
  };
  const remove = async () => {
    if (!sel || !confirm(t("Delete this persona? Scenarios using it keep their text but lose the avatar."))) return;
    await api.del(`/personas/${sel.id}`); open(null); load();
  };
  const generate = async (useUpload: boolean) => {
    if (!sel) return;
    setMsg("");
    try {
      replace(await api.post<Persona>(`/personas/${sel.id}/avatar/generate?use_upload=${useUpload}`));
      setMsg(t("Generating the portrait and expressions — this takes about a minute."));
    } catch (e) { setMsg((e as Error).message); }
  };
  const upload = async (f: File) => {
    if (!sel) return;
    const fd = new FormData(); fd.append("file", f);
    setBusy("upload"); setMsg("");
    try { replace(await api.post<Persona>(`/personas/${sel.id}/avatar/upload`, fd)); setMsg(t("Picture uploaded. Generate expressions from it so the face follows the mood.")); }
    catch (e) { setMsg((e as Error).message); } finally { setBusy(""); if (file.current) file.current.value = ""; }
  };
  const clearAvatar = async () => { if (sel) replace(await api.del<Persona>(`/personas/${sel.id}/avatar`)); };

  if (!rows) return <Loading />;
  const field = (k: keyof Draft, label: string, area = false) => (
    <label className={area ? "full" : ""}>{t(label)}
      {area ? <textarea rows={3} value={String(d[k] ?? "")} onChange={(e) => set(k, e.target.value as never)} disabled={!!sel && !sel.can_edit} />
        : <input value={String(d[k] ?? "")} onChange={(e) => set(k, e.target.value as never)} disabled={!!sel && !sel.can_edit} />}
    </label>
  );
  const editable = !sel || sel.can_edit;
  const generating = sel?.avatar_status === "generating";

  return (
    <>
      <header className="page-head">
        <div><h1>{t("Persona library")}</h1>
          <p className="muted">{t("Reusable customer types with a face. Link one to any scenario; its expression follows the mood during the call and its curveballs make every attempt different.")}</p></div>
        <button onClick={() => open(null)}>＋ {t("New persona")}</button>
      </header>
      <div className="split">
        <div className="persona-grid">
          {rows.map((p) => (
            <button key={p.id} className={`persona-card${sel?.id === p.id ? " active" : ""}`} onClick={() => open(p)}>
              <PersonaAvatar personaId={p.avatar_moods.length ? p.id : null} name={p.name} size="lg" version={p.avatar_version} />
              <strong>{p.name}</strong>
              <small className="muted">{p.role}</small>
              {p.archetype && <Badge tone="lang">{p.archetype}</Badge>}
              {p.avatar_status === "generating" && <small>⏳ {t("Generating…")}</small>}
            </button>
          ))}
        </div>
        <Card>
          <h2>{d.id ? d.name : t("New persona")}</h2>
          <div className="form-grid">
            {field("name", "Name")}
            {field("role", "Role")}
            {field("archetype", "Archetype (e.g. Sceptical CFO)")}
            <label>Voice (Sarvam)<select value={d.voice_speaker} disabled={!editable} onChange={(e) => set("voice_speaker", e.target.value)}>
              {meta && Object.entries(meta.speakers).map(([k, g]) => <option key={k} value={k}>{k} ({g})</option>)}</select></label>
            {field("personality", "Personality & communication style", true)}
            {field("background", "Background", true)}
            {field("hidden_goals", "Hidden goals / objections", true)}
            {field("appearance", "Appearance (used to generate the avatar)", true)}
          </div>
          <h3>{t("Curveballs")}</h3>
          <p className="muted"><small>{t("Twists one of which may be dropped in mid-call in any scenario that uses this persona.")}</small></p>
          <ul className="curveballs">
            {d.curveballs.map((c, i) => <li key={i}><span>{c}</span>{editable && <button type="button" className="ghost small" onClick={() => set("curveballs", d.curveballs.filter((_, j) => j !== i))}>✕</button>}</li>)}
          </ul>
          {editable && <div className="row">
            <input value={ball} placeholder={t("e.g. Says their boss just walked in and they have two minutes")} onChange={(e) => setBall(e.target.value)} />
            <button type="button" className="ghost" disabled={!ball.trim()} onClick={() => { set("curveballs", [...d.curveballs, ball.trim()]); setBall(""); }}>{t("Add")}</button>
          </div>}
          {editable && <div className="row" style={{ marginTop: 16 }}>
            <button onClick={save} disabled={!!busy || !d.name.trim() || !d.role.trim()}>{busy === "save" ? t("Saving…") : t("Save persona")}</button>
            {sel && <button className="ghost danger" onClick={remove}>{t("Delete")}</button>}
          </div>}

          {sel && <>
            <h3>{t("Avatar")}</h3>
            <div className="avatar-editor">
              <PersonaAvatar personaId={sel.avatar_moods.length ? sel.id : null} name={sel.name} size="xl" version={sel.avatar_version} speaking={generating} />
              <div>
                <p className="muted"><small>{t("Upload a picture (PNG, JPEG or WebP, up to 8 MB), or generate a 3D-cartoon portrait from the appearance above. Expressions are then made for every mood, so the face changes as the conversation goes.")}</small></p>
                {sel.can_edit && <div className="row wrap">
                  <input ref={file} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
                  <button className="ghost" disabled={generating || !!busy} onClick={() => file.current?.click()}>⬆ {busy === "upload" ? t("Uploading…") : t("Upload picture")}</button>
                  <button disabled={generating} onClick={() => generate(false)}>✨ {t("Generate avatar")}</button>
                  {sel.avatar_moods.includes("neutral") && <button className="ghost" disabled={generating} onClick={() => generate(true)}>🎭 {t("Generate expressions from my picture")}</button>}
                  {sel.avatar_moods.length > 0 && <button className="ghost danger" disabled={generating} onClick={clearAvatar}>{t("Remove")}</button>}
                </div>}
                {generating && <p>⏳ {t("Generating… about a minute. You can leave this page.")}</p>}
                {sel.avatar_status === "failed" && sel.avatar_error && <p className="error">{sel.avatar_error}</p>}
              </div>
            </div>
            {sel.avatar_moods.length > 0 && <div className="mood-strip">
              {AVATAR_MOODS.map((m) => (
                <figure key={m} className={sel.avatar_moods.includes(m) ? "" : "missing"}>
                  {sel.avatar_moods.includes(m) ? <img src={avatarUrl(sel.id, m, sel.avatar_version)} alt={m} /> : <div className="avatar sm">?</div>}
                  <figcaption>{t(m)}</figcaption>
                </figure>
              ))}
            </div>}
          </>}
          {msg && <p className="muted">{msg}</p>}
        </Card>
      </div>
    </>
  );
}
