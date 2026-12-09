import { NavLink, Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { AppProvider, useApp } from "./context";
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
import AuditLog from "./pages/AuditLog";

function Shell() {
  const { user, meta, loading, logout } = useApp();
  const nav = useNavigate();
  if (loading) return <Loading />;
  if (!user) return <Routes><Route path="*" element={<Login />} /></Routes>;
  const isMgr = user.role === "manager" || user.role === "admin";

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="logo">aalai<span>roleplay</span></div>
        <nav>
          <NavLink to="/" end>🎭 Practice Library</NavLink>
          <NavLink to="/assignments">📌 Assignments</NavLink>
          <NavLink to="/progress">📈 My Progress</NavLink>
          <NavLink to="/history">🗂️ Session History</NavLink>
          {isMgr && <div className="nav-section">Manage</div>}
          {isMgr && <NavLink to="/team">👥 Team Analytics</NavLink>}
          {isMgr && <NavLink to="/builder">🛠️ Scenario Builder</NavLink>}
          {user.role === "admin" && <NavLink to="/audit">🔐 Audit Log</NavLink>}
        </nav>
        <div className="sidebar-foot">
          {meta && (
            <div className="providers">
              <span className={meta.providers.llm === "openai" ? "on" : "off"}>LLM: {meta.providers.llm === "openai" ? `OpenAI ${meta.providers.model}` : "demo mode"}</span>
              <span className={meta.providers.voice === "sarvam" ? "on" : "off"}>Voice: {meta.providers.voice === "sarvam" ? "Sarvam AI" : "browser"}</span>
            </div>
          )}
          <div className="me"><b>{user.name}</b><small>{user.role} · {user.team}</small></div>
          <button className="ghost" onClick={() => { logout(); nav("/"); }}>Sign out</button>
        </div>
      </aside>
      <main className="content">
        <Routes>
          <Route path="/" element={<Library />} />
          <Route path="/scenario/:id" element={<Briefing />} />
          <Route path="/session/:id" element={<Roleplay />} />
          <Route path="/report/:id" element={<Report />} />
          <Route path="/progress" element={<Progress />} />
          <Route path="/history" element={<History />} />
          <Route path="/assignments" element={<Assignments />} />
          {isMgr && <Route path="/team" element={<Team />} />}
          {isMgr && <Route path="/builder" element={<Builder />} />}
          {isMgr && <Route path="/builder/:id" element={<Builder />} />}
          {user.role === "admin" && <Route path="/audit" element={<AuditLog />} />}
          <Route path="*" element={<Navigate to="/" />} />
        </Routes>
      </main>
    </div>
  );
}

export default function App() {
  return <AppProvider><Shell /></AppProvider>;
}
