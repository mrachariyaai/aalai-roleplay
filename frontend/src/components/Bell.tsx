import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { useT } from "../i18n";

interface Note { id: string; kind: string; title: string; body: string; link: string; read: boolean; created_at: string }
const ICON: Record<string, string> = { review: "🧑‍🏫", comment: "💬", path_assigned: "🧭", path_step: "🔓", path_completed: "🏆", call_ready: "📞" };

export default function Bell() {
  const t = useT();
  const nav = useNavigate();
  const [data, setData] = useState<{ unread: number; items: Note[] }>({ unread: 0, items: [] });
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const load = () => api.get<{ unread: number; items: Note[] }>("/notifications").then(setData).catch(() => {});
  useEffect(() => {
    load();
    const timer = window.setInterval(load, 45_000);
    const close = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("click", close);
    return () => { window.clearInterval(timer); document.removeEventListener("click", close); };
  }, []);
  const go = async (n: Note) => {
    setOpen(false);
    if (!n.read) await api.post(`/notifications/${n.id}/read`).catch(() => {});
    load();
    if (n.link) nav(n.link);
  };
  return (
    <div className="bell" ref={ref}>
      <button className="ghost bell-btn" onClick={() => { setOpen(!open); if (!open) load(); }} aria-label={t("Notifications")}>
        🔔 {t("Notifications")}{data.unread > 0 && <span className="bell-count">{data.unread > 9 ? "9+" : data.unread}</span>}
      </button>
      {open && (
        <div className="bell-menu">
          <div className="row"><b className="grow">{t("Notifications")}</b>
            {data.unread > 0 && <button className="link small" onClick={async () => { await api.post("/notifications/read-all"); load(); }}>{t("Mark all read")}</button>}</div>
          {data.items.length === 0 && <p className="muted"><small>{t("Nothing yet.")}</small></p>}
          {data.items.map((n) => (
            <button key={n.id} className={`bell-item ${n.read ? "" : "unread"}`} onClick={() => go(n)}>
              <span>{ICON[n.kind] ?? "•"}</span>
              <span className="grow"><b>{n.title}</b>{n.body && <small>{n.body}</small>}<small className="muted">{new Date(n.created_at).toLocaleString()}</small></span>
            </button>))}
        </div>
      )}
    </div>
  );
}
