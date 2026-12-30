import { Activity, BarChart3, Boxes, KeyRound, LayoutDashboard, LogOut, Menu, MessageSquare, Moon, ScrollText, Settings as Cog, Shield, ShieldCheck, Sun } from "lucide-react";
import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { api, AppContext, Me, session } from "./api";
import "./index.css";
import Analytics from "./pages/Analytics";
import Audit from "./pages/Audit";
import Gateway from "./pages/Gateway";
import Models from "./pages/Models";
import Overview from "./pages/Overview";
import Playground from "./pages/Playground";
import Privacy from "./pages/Privacy";
import Settings from "./pages/Settings";
import Tracing from "./pages/Tracing";
import { ErrorNote, Field, Form, Loading } from "./ui";

const PAGES = [
  { path: "/", label: "Overview", icon: LayoutDashboard, need: "dashboard:read", page: Overview },
  { path: "/playground", label: "AI Playground", icon: MessageSquare, need: "inference", page: Playground },
  { path: "/models", label: "Models", icon: Boxes, need: "dashboard:read", page: Models },
  { path: "/privacy", label: "Privacy & PII", icon: Shield, need: "dashboard:read", page: Privacy },
  { path: "/gateway", label: "API Gateway", icon: KeyRound, need: "keys:manage", page: Gateway },
  { path: "/tracing", label: "Request Tracing", icon: Activity, need: "audit:read", page: Tracing },
  { path: "/audit", label: "Audit Logs", icon: ScrollText, need: "audit:read", page: Audit },
  { path: "/analytics", label: "Analytics", icon: BarChart3, need: "dashboard:read", page: Analytics },
  { path: "/settings", label: "Settings", icon: Cog, need: "dashboard:read", page: Settings },
];

function Login({ done }: { done: () => void }) {
  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <div className="card w-full max-w-sm space-y-3 !p-6">
        <div className="flex items-center gap-2 text-lg font-semibold"><ShieldCheck className="h-6 w-6 text-indigo-600" /> Private AI Gateway</div>
        <Form submit="Sign in" className="space-y-2" onSubmit={async (f) => {
          session.set((await api("/admin/auth/login", "POST", f)).access_token);
          done();
        }}>
          <Field label="Email"><input className="input" name="email" type="email" required autoComplete="username" /></Field>
          <Field label="Password"><input className="input" name="password" type="password" required autoComplete="current-password" /></Field>
        </Form>
      </div>
    </div>
  );
}

function readTheme() {
  try { const t = localStorage.getItem("theme"); if (t) return t === "dark"; } catch { /* storage blocked */ }
  return matchMedia("(prefers-color-scheme: dark)").matches;
}

function App() {
  const [me, setMe] = useState<Me>();
  const [error, setError] = useState<string>();
  const [authed, setAuthed] = useState(!!session.get());
  const [tenant, setTenant] = useState("");
  const [dark, setDark] = useState(readTheme);
  const [open, setOpen] = useState(false);
  const location = useLocation();

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    try { localStorage.setItem("theme", dark ? "dark" : "light"); } catch { /* storage blocked */ }
  }, [dark]);
  useEffect(() => {
    if (authed) api<Me>("/admin/me").then((m) => { setMe(m); setTenant(m.tenants[0]?.id ?? ""); }).catch((e) => setError(e.message));
  }, [authed]);
  useEffect(() => setOpen(false), [location]);

  if (!authed) return <Login done={() => setAuthed(true)} />;
  if (!me) return error ? <div className="p-6"><ErrorNote message={error} /></div> : <Loading />;
  const pages = PAGES.filter((p) => me.permissions.includes(p.need));

  return (
    <AppContext.Provider value={{ me, tenant, dark }}>
      <div className="min-h-screen lg:flex">
        <aside className={`${open ? "block" : "hidden"} border-r border-slate-200 bg-white p-3 dark:border-gray-800 dark:bg-gray-900 lg:sticky lg:top-0 lg:block lg:h-screen lg:w-56 lg:shrink-0`}>
          <div className="mb-4 flex items-center gap-2 px-2 font-semibold"><ShieldCheck className="h-5 w-5 text-indigo-600" /> Private AI Gateway</div>
          <nav className="space-y-0.5">
            {pages.map(({ path, label, icon: Icon }) => (
              <NavLink key={path} to={path} end className={({ isActive }) => `flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm ${isActive ? "bg-indigo-50 font-medium text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300" : "hover:bg-slate-100 dark:hover:bg-gray-800"}`}>
                <Icon className="h-4 w-4" /> {label}
              </NavLink>
            ))}
          </nav>
        </aside>
        <div className="min-w-0 flex-1">
          <header className="flex flex-wrap items-center gap-2 border-b border-slate-200 px-4 py-2 dark:border-gray-800">
            <button className="btn-ghost lg:hidden" aria-label="Menu" onClick={() => setOpen(!open)}><Menu className="h-4 w-4" /></button>
            <select aria-label="Tenant" className="input !w-auto" value={tenant} onChange={(e) => setTenant(e.target.value)}>
              {me.tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
            <div className="ml-auto flex items-center gap-2 text-sm">
              <span className="hidden text-slate-500 sm:inline">{me.email} · {me.role.replace("_", " ")}</span>
              <button className="btn-ghost" aria-label="Toggle theme" onClick={() => setDark(!dark)}>{dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}</button>
              <button className="btn-ghost" aria-label="Sign out" onClick={() => { session.set(null); window.location.assign("/"); }}><LogOut className="h-4 w-4" /></button>
            </div>
          </header>
          {me.demo_mode && (
            <div className="border-b border-amber-300 bg-amber-50 px-4 py-1.5 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200">
              <strong>Demo mode.</strong> The model <code>demo-simulator</code> returns simulated text, not LLM inference. Metrics come from real gateway requests; those served by the simulator are marked simulated.
            </div>
          )}
          <main className="mx-auto max-w-7xl p-4" key={tenant}>
            <Routes>
              {pages.map(({ path, page: P }) => <Route key={path} path={path} element={<P />} />)}
              <Route path="*" element={<Navigate to={pages[0]?.path ?? "/"} replace />} />
            </Routes>
          </main>
        </div>
      </div>
    </AppContext.Provider>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><BrowserRouter><App /></BrowserRouter></StrictMode>);
