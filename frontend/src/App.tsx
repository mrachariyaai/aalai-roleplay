import { NavLink, Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { AppProvider, useApp } from "./context";
import { I18nProvider, NATIVE_NAMES, useI18n } from "./i18n";
import { Loading } from "./components/ui";
import Login from "./pages/Login";
import Library from "./pages/Library";
import Briefing from "./pages/Briefing";
import Roleplay from "./pages/Roleplay";
import Report from "./pages/Report";
import Progress from "./pages/Progress";
import History from "./pages/History";
import Assignments from "./pages/Assignments";
import Team from "./pages/Team";
import Builder from "./pages/Builder";
import Personas from "./pages/Personas";
import Engagement from "./pages/Engagement";
import Compliance from "./pages/Compliance";
import AuditLog from "./pages/AuditLog";
import Certificates from "./pages/Certificates";
import Verify from "./pages/Verify";
import Lms from "./pages/Lms";
import LmsLaunch from "./pages/LmsLaunch";
import Identity from "./pages/Identity";
import SsoCallback from "./pages/SsoCallback";
import Reviews from "./pages/Reviews";
import Paths from "./pages/Paths";
import PathDetail from "./pages/PathDetail";
import PathBuilder from "./pages/PathBuilder";
import Calls from "./pages/Calls";
import CallReport from "./pages/CallReport";
import MyData from "./pages/MyData";
import Privacy from "./pages/Privacy";
import Bell from "./components/Bell";

function Shell() {
  const { user, meta, loading, logout, setLanguage } = useApp();
  const { t, lang, translating } = useI18n();
  const nav = useNavigate();
  if (loading) return <Loading />;
  if (!user) return <Routes><Route path="/verify/:code" element={<Verify />} /><Route path="/sso/callback" element={<SsoCallback />} /><Route path="*" element={<Login />} /></Routes>;
  const isMgr = user.role === "manager" || user.role === "admin";

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="logo">aalai<span>roleplay</span></div>
        <nav>
          <NavLink to="/" end>🎭 {t("Practice Library")}</NavLink>
          <NavLink to="/paths">🧭 {t("Learning paths")}</NavLink>
          <NavLink to="/assignments">📌 {t("Assignments")}</NavLink>
          <NavLink to="/progress">📈 {t("My Progress")}</NavLink>
          <NavLink to="/engagement">🔥 {t("Goals & badges")}</NavLink>
          <NavLink to="/history">🗂️ {t("Session History")}</NavLink>
          <NavLink to="/calls">📞 {t("Real calls")}</NavLink>
          <NavLink to="/certificates">🎓 {t("Certificates")}</NavLink>
          {isMgr && <div className="nav-section">{t("Manage")}</div>}
          {isMgr && <NavLink to="/reviews">🧑‍🏫 {t("Review queue")}</NavLink>}
          {isMgr && <NavLink to="/compliance">⚖️ {t("Compliance")}</NavLink>}
          {isMgr && <NavLink to="/team">👥 {t("Team Analytics")}</NavLink>}
          {isMgr && <NavLink to="/builder">🛠️ {t("Scenario Builder")}</NavLink>}
          {isMgr && <NavLink to="/personas">🧑‍🎤 {t("Persona library")}</NavLink>}
          {isMgr && <NavLink to="/lms">🔌 {t("LMS Integration")}</NavLink>}
          {user.role === "admin" && <NavLink to="/identity">🪪 {t("Identity & provisioning")}</NavLink>}
          {user.role === "admin" && <NavLink to="/privacy">🛡️ {t("Data & privacy")}</NavLink>}
          {user.role === "admin" && <NavLink to="/audit">🔐 {t("Audit Log")}</NavLink>}
          <NavLink to="/my-data">🔒 {t("My data")}</NavLink>
        </nav>
        <div className="sidebar-foot">
          <Bell />
          {meta && (
            <div className="providers">
              <span className={meta.providers.llm === "openai" ? "on" : "off"}>LLM: {meta.providers.llm === "openai" ? `OpenAI ${meta.providers.model}` : "demo mode"}</span>
              <span className={meta.providers.voice === "browser" ? "off" : "on"}>Voice: {{ sarvam: "Sarvam AI", openai: "OpenAI" }[meta.providers.voice] ?? "browser"}</span>
            </div>
          )}
          <label className="lang-switch">🌐 {t("Language")} {translating && <span className="translating">{t("translating…")}</span>}
            <select value={lang} onChange={(e) => setLanguage(e.target.value)}>
              {Object.entries(meta?.languages ?? { "en-IN": "English (India)" }).map(([k, v]) => <option key={k} value={k}>{NATIVE_NAMES[k] ? `${NATIVE_NAMES[k]} · ${v}` : v}</option>)}
            </select>
          </label>
          <div className="me"><b>{user.name}</b><small>{t(user.role)} · {user.team}</small></div>
          <button className="ghost" onClick={() => { logout(); nav("/"); }}>{t("Sign out")}</button>
        </div>
      </aside>
      <main className="content">
        <Routes>
          <Route path="/" element={<Library />} />
          <Route path="/scenario/:id" element={<Briefing />} />
          <Route path="/session/:id" element={<Roleplay />} />
          <Route path="/report/:id" element={<Report />} />
          <Route path="/progress" element={<Progress />} />
          <Route path="/engagement" element={<Engagement />} />
          <Route path="/history" element={<History />} />
          <Route path="/assignments" element={<Assignments />} />
          <Route path="/certificates" element={<Certificates />} />
          <Route path="/paths" element={<Paths />} />
          <Route path="/paths/:id" element={<PathDetail />} />
          <Route path="/calls" element={<Calls />} />
          <Route path="/calls/:id" element={<CallReport />} />
          {isMgr && <Route path="/paths/new" element={<PathBuilder />} />}
          {isMgr && <Route path="/paths/:id/edit" element={<PathBuilder />} />}
          {isMgr && <Route path="/reviews" element={<Reviews />} />}
          {isMgr && <Route path="/compliance" element={<Compliance />} />}
          <Route path="/verify/:code" element={<Verify />} />
          <Route path="/sso/callback" element={<SsoCallback />} />
          <Route path="/lms/launch/:scenarioId" element={<LmsLaunch />} />
          {isMgr && <Route path="/lms" element={<Lms />} />}
          {isMgr && <Route path="/team" element={<Team />} />}
          {isMgr && <Route path="/builder" element={<Builder />} />}
          {isMgr && <Route path="/personas" element={<Personas />} />}
          {isMgr && <Route path="/builder/:id" element={<Builder />} />}
          {user.role === "admin" && <Route path="/identity" element={<Identity />} />}
          {user.role === "admin" && <Route path="/audit" element={<AuditLog />} />}
          {user.role === "admin" && <Route path="/privacy" element={<Privacy />} />}
          <Route path="/my-data" element={<MyData />} />
          <Route path="*" element={<Navigate to="/" />} />
        </Routes>
      </main>
    </div>
  );
}

export default function App() {
  return <I18nProvider><AppProvider><Shell /></AppProvider></I18nProvider>;
}
