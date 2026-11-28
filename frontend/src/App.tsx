import { useCallback, useEffect, useState } from "react";
import { MotionConfig, motion } from "motion/react";
import { api, can, session, type Session } from "./api";
import { NOT_VERIFIED_NOTE } from "./format";
import AuditPage from "./pages/AuditPage";
import ChequePage from "./pages/ChequePage";
import CheckerQueue from "./pages/CheckerQueue";
import HomePage from "./pages/HomePage";
import LoginPage from "./pages/LoginPage";
import ReviewQueue from "./pages/ReviewQueue";
import UploadPage from "./pages/UploadPage";
import { useTheme } from "./ThemeContext";
import { HealthDot, Tooltip } from "./components/ui";
import {
  Home, Upload, ClipboardList, ShieldCheck, FileSearch, Sun, Moon, Monitor,
  LogOut, PanelLeftClose, PanelLeft, ChevronDown, Menu, X,
} from "lucide-react";

// ── Tiny hash router ──
function useHash(): string {
  const [h, setH] = useState(location.hash || "#/");
  useEffect(() => {
    const on = () => setH(location.hash || "#/");
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  return h;
}

// ── Page title mapping ──
function pageTitle(path: string): string {
  if (path.startsWith("cheque/")) return "Cheque Inspection";
  if (path.startsWith("audit")) return "Audit Trail";
  const map: Record<string, string> = {
    "": "Operations Dashboard",
    upload: "Upload Cheque",
    review: "Review Queue",
    checker: "Checker Queue",
  };
  return map[path] ?? "Operations Dashboard";
}

// ── Health hook (authenticated /health polling) ──
function useHealth(loggedIn: boolean) {
  const [status, setStatus] = useState<{ healthy: boolean; unavailable: string[] }>({ healthy: true, unavailable: [] });
  useEffect(() => {
    if (!loggedIn) return;
    let alive = true;
    const check = async () => {
      try {
        const data = await api.health();
        const unavail = data.degraded?.length
          ? data.degraded
          : Object.entries(data.components ?? {})
              .filter(([, v]) => !v?.ready)
              .map(([k]) => k);
        if (alive) setStatus({ healthy: unavail.length === 0, unavailable: unavail });
      } catch {
        if (alive) setStatus({ healthy: false, unavailable: ["API unreachable"] });
      }
    };
    check();
    const t = setInterval(check, 30_000);
    return () => { alive = false; clearInterval(t); };
  }, [loggedIn]);
  return status;
}

// ── Nav items ──
const NAV_ITEMS = [
  { key: "", href: "#/", label: "Dashboard", icon: Home, perm: () => true },
  { key: "upload", href: "#/upload", label: "Upload", icon: Upload, perm: (r: string) => can.upload(r as never) },
  { key: "review", href: "#/review", label: "Review Queue", icon: ClipboardList, perm: (r: string) => can.review(r as never) },
  { key: "checker", href: "#/checker", label: "Checker Queue", icon: ShieldCheck, perm: (r: string) => can.check(r as never) },
  { key: "audit", href: "#/audit", label: "Audit", icon: FileSearch, perm: (r: string) => can.audit(r as never) },
];

// ── Theme Toggle ──
export function ThemeToggle() {
  const { mode, setMode } = useTheme();
  const [open, setOpen] = useState(false);
  const opts: { key: "light" | "dark" | "system"; icon: typeof Sun; label: string }[] = [
    { key: "light", icon: Sun, label: "Light" },
    { key: "dark", icon: Moon, label: "Dark" },
    { key: "system", icon: Monitor, label: "System" },
  ];
  const current = opts.find((o) => o.key === mode) ?? opts[2];
  const Icon = current.icon;

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  return (
    <div className="relative">
      <button type="button" onClick={() => setOpen(!open)}
        className="flex items-center gap-1.5 rounded-[var(--radius-md)] border border-border bg-surface-raised px-2.5 py-1.5 text-xs font-medium text-foreground-muted hover:text-foreground hover:bg-surface-sunken focus-ring transition-colors cursor-pointer"
        aria-label={`Theme: ${current.label}`} aria-expanded={open}>
        <Icon className="h-4 w-4" />
        <span className="hidden sm:inline">{current.label}</span>
        <ChevronDown className="h-3 w-3" />
      </button>
      {open && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setOpen(false)} />
          <div className="absolute right-0 top-full z-50 mt-1 rounded-[var(--radius-md)] border border-border bg-surface-overlay shadow-[var(--shadow-overlay)] py-1 min-w-[130px]" role="menu">
            {opts.map((o) => {
              const OIcon = o.icon;
              return (
                <button key={o.key} type="button" role="menuitemradio" aria-checked={o.key === mode}
                  onClick={() => { setMode(o.key); setOpen(false); }}
                  className={`flex w-full items-center gap-2 px-3 py-1.5 text-sm transition-colors hover:bg-surface-sunken cursor-pointer
                    ${o.key === mode ? "text-brand-600 dark:text-brand-400 font-medium" : "text-foreground-muted"}`}>
                  <OIcon className="h-4 w-4" /> {o.label}
                </button>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}

// ── Role badge ──
const ROLE_COLORS: Record<string, string> = {
  uploader: "bg-indigo-900/60 text-indigo-200 border border-indigo-700/60",
  reviewer: "bg-amber-900/60 text-amber-200 border border-amber-700/60",
  checker: "bg-emerald-900/60 text-emerald-200 border border-emerald-700/60",
  bank_admin: "bg-sky-900/60 text-sky-200 border border-sky-700/60",
  auditor: "bg-violet-900/60 text-violet-200 border border-violet-700/60",
};

export default function App() {
  const hash = useHash();
  const [s, setS] = useState<Session | null>(session.get());
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);

  const isLoggedIn = !!s && hash !== "#/login";
  const health = useHealth(isLoggedIn);

  useEffect(() => { setMobileOpen(false); }, [hash]);
  useEffect(() => {
    if (!mobileOpen) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setMobileOpen(false); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [mobileOpen]);

  const handleLogout = useCallback(() => {
    session.clear();
    setS(null);
    location.hash = "#/login";
  }, []);

  if (!isLoggedIn || !s) {
    return (
      <MotionConfig reducedMotion="user">
        <LoginPage onLogin={(x) => { setS(x); location.hash = "#/"; }} />
      </MotionConfig>
    );
  }

  const parts = hash.replace(/^#\//, "").split("/");
  const activePath = parts[0];
  const title = pageTitle(parts.join("/"));

  let page;
  switch (parts[0]) {
    case "upload": page = <UploadPage />; break;
    case "cheque": page = <ChequePage id={parts[1]} role={s.role} />; break;
    case "review": page = <ReviewQueue />; break;
    case "checker": page = <CheckerQueue />; break;
    case "audit": page = <AuditPage id={parts[1]} />; break;
    default: page = <HomePage />; break;
  }

  const renderSidebarContent = (collapsed: boolean) => (
    <>
      <div className={`flex items-center gap-3 px-4 py-4 border-b border-white/10 ${collapsed ? "justify-center" : ""}`}>
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[var(--radius-md)] bg-brand-600 text-white font-bold text-sm">CC</div>
        {!collapsed && (
          <div className="min-w-0">
            <div className="text-sm font-semibold text-white truncate">ChequeCheck V2</div>
            <div className="text-[11px] text-slate-400 truncate">CTS-2010 Console</div>
          </div>
        )}
      </div>

      <nav className="flex-1 px-2.5 py-4 space-y-1" aria-label="Primary navigation">
        {NAV_ITEMS.filter((n) => n.perm(s.role)).map((n) => {
          const active = n.key === activePath || (n.key === "" && activePath === "");
          const Icon = n.icon;
          return (
            <a key={n.key} href={n.href} title={collapsed ? n.label : undefined}
              className={`flex items-center gap-3 rounded-[var(--radius-md)] px-3 py-2 text-sm font-medium transition-colors duration-[var(--transition-fast)] focus-ring
                ${collapsed ? "justify-center" : ""}
                ${active ? "bg-brand-600/25 text-white border border-brand-500/30" : "text-sidebar-text hover:text-sidebar-text-active hover:bg-sidebar-hover"}`}>
              <Icon className="h-4 w-4 shrink-0" aria-hidden />
              {!collapsed && <span>{n.label}</span>}
            </a>
          );
        })}
      </nav>

      <div className="border-t border-white/10 px-3 py-3">
        <div className={`flex items-center gap-3 ${collapsed ? "flex-col" : ""}`}>
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand-600 text-white text-xs font-semibold uppercase">
            {s.username[0]}
          </div>
          {!collapsed && (
            <div className="flex-1 min-w-0">
              <div className="text-sm font-medium text-white truncate">{s.username}</div>
              <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-medium ${ROLE_COLORS[s.role] ?? "bg-neutral-700 text-neutral-300"}`}>
                {s.role.replace("_", " ")}
              </span>
            </div>
          )}
          <Tooltip content="Sign out">
            <button type="button" onClick={handleLogout}
              className="text-sidebar-text hover:text-white transition-colors p-1.5 rounded-[var(--radius-sm)] focus-ring cursor-pointer"
              aria-label="Sign out">
              <LogOut className="h-4 w-4" />
            </button>
          </Tooltip>
        </div>
      </div>
    </>
  );

  return (
    <MotionConfig reducedMotion="user">
      <div className="flex h-screen overflow-hidden bg-surface text-foreground">
        {/* Desktop sidebar (>= 900px) */}
        <aside className={`hidden min-[900px]:flex flex-col bg-sidebar-bg transition-[width] duration-200 shrink-0 ${sidebarCollapsed ? "w-16" : "w-60"}`}>
          {renderSidebarContent(sidebarCollapsed)}
        </aside>

        {/* Mobile / tablet drawer (< 900px) */}
        {mobileOpen && (
          <div className="fixed inset-0 z-50 min-[900px]:hidden" onClick={() => setMobileOpen(false)}>
            <div className="absolute inset-0 bg-black/50" />
            <aside className="relative flex flex-col bg-sidebar-bg w-64 h-full shadow-xl" onClick={(e) => e.stopPropagation()}
              role="dialog" aria-modal="true" aria-label="Navigation menu">
              <button type="button" onClick={() => setMobileOpen(false)}
                className="absolute top-3.5 right-3 text-slate-300 hover:text-white p-1 rounded focus-ring" aria-label="Close sidebar">
                <X className="h-5 w-5" />
              </button>
              {renderSidebarContent(false)}
            </aside>
          </div>
        )}

        {/* Main content area */}
        <div className="flex flex-1 flex-col overflow-hidden min-w-0">
          <header className="flex items-center gap-3 border-b border-border bg-surface-raised px-4 py-3 lg:px-6 shrink-0">
            <button type="button" onClick={() => setMobileOpen(true)}
              className="min-[900px]:hidden text-foreground-muted hover:text-foreground focus-ring rounded-[var(--radius-sm)] p-1.5 cursor-pointer"
              aria-label="Open menu">
              <Menu className="h-5 w-5" />
            </button>

            <button type="button" onClick={() => setSidebarCollapsed(!sidebarCollapsed)}
              className="hidden min-[900px]:flex text-foreground-muted hover:text-foreground focus-ring rounded-[var(--radius-sm)] p-1.5 cursor-pointer"
              aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}>
              {sidebarCollapsed ? <PanelLeft className="h-5 w-5" /> : <PanelLeftClose className="h-5 w-5" />}
            </button>

            <h1 className="text-base sm:text-lg font-semibold text-foreground truncate">{title}</h1>

            <div className="ml-auto flex items-center gap-2 sm:gap-3">
              <HealthDot status={health.healthy ? "healthy" : "degraded"} unavailable={health.unavailable} />
              <ThemeToggle />
            </div>
          </header>

          <main className="flex-1 overflow-y-auto">
            <motion.div
              key={hash}
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.16 }}
              className="mx-auto max-w-7xl px-4 py-6 lg:px-6"
            >
              {page}
            </motion.div>
          </main>

          <footer className="border-t border-border bg-surface-raised px-4 py-2.5 lg:px-6 shrink-0">
            <p className="text-xs text-foreground-muted">{NOT_VERIFIED_NOTE}</p>
          </footer>
        </div>
      </div>
    </MotionConfig>
  );
}
