import { useState } from "react";
import { NavLink, Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { DictationInput } from "./stt";
import Assistant from "./pages/Assistant";
import EnquiryDetail from "./pages/EnquiryDetail";
import Enquiries from "./pages/Enquiries";
import Meetings from "./pages/Meetings";
import Messages from "./pages/Messages";
import Search from "./pages/Search";
import Tasks from "./pages/Tasks";

const NAV = [
  ["/enquiries", "Enquiries"],
  ["/tasks", "Tasks"],
  ["/meetings", "Meetings"],
  ["/messages", "Messages"],
  ["/assistant", "Assistant"],
] as const;

export default function App() {
  const [q, setQ] = useState("");
  const [menu, setMenu] = useState(false);
  const navigate = useNavigate();
  const go = (term: string) => term.trim() && navigate(`/search?q=${encodeURIComponent(term.trim())}`);
  return (
    <div className="shell">
      <header className="topbar">
        <button className="icon-btn nav-toggle" aria-label="Menu" aria-expanded={menu} onClick={() => setMenu((m) => !m)}>
          ☰
        </button>
        <span className="brand">Workspace</span>
        <form className="global-search" role="search" onSubmit={(e) => { e.preventDefault(); go(q); }}>
          <DictationInput
            type="search"
            aria-label="Search everything"
            placeholder="Search enquiries, tasks, meetings…"
            value={q}
            onValueChange={setQ}
            context="global.search"
            compact
            onDictated={(_text, value) => go(value)}
          />
        </form>
      </header>
      <nav className={`sidebar ${menu ? "is-open" : ""}`} onClick={() => setMenu(false)}>
        {NAV.map(([to, label]) => (
          <NavLink key={to} to={to}>{label}</NavLink>
        ))}
      </nav>
      <main className="content">
        <Routes>
          <Route path="/" element={<Navigate to="/enquiries" replace />} />
          <Route path="/enquiries" element={<Enquiries />} />
          <Route path="/enquiries/:id" element={<EnquiryDetail />} />
          <Route path="/tasks" element={<Tasks />} />
          <Route path="/meetings" element={<Meetings />} />
          <Route path="/messages" element={<Messages />} />
          <Route path="/assistant" element={<Assistant />} />
          <Route path="/search" element={<Search />} />
          <Route path="*" element={<p>Page not found.</p>} />
        </Routes>
      </main>
    </div>
  );
}
