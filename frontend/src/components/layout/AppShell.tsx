import { useEffect, useState, type ReactNode } from "react";
import { AnimatePresence, motion } from "motion/react";
import { ChevronDown, LogOut, Menu as MenuIcon, Monitor, Moon, PanelLeftClose, PanelLeftOpen, Settings, Sun, X } from "lucide-react";
import { api, type Session } from "../../api";
import { ROLE_LABEL } from "../../format";
import { NAV } from "../../lib/roles";
import { navigate, type Route } from "../../lib/router";
import { useTheme } from "../../context/ThemeContext";
import { Menu, MenuItem } from "../common/overlays";
import { Tooltip } from "../common/primitives";
import { LogoMark, ThemeToggle } from "./Brand";

/* ── Health (GET /health, authenticated) ─────────────────────────── */
function useHealth() {
  const [h, setH] = useState<{ ok: boolean | null; degraded: string[]; chainOk: boolean | null }>({ ok: null, degraded: [], chainOk: null });
  useEffect(() => {
    let alive = true;
    const run = () => api.health()
      .then((d) => alive && setH({ ok: d.degraded.length === 0, degraded: d.degraded, chainOk: d.audit_chain.ok }))
      .catch(() => alive && setH({ ok: false, degraded: ["API unreachable"], chainOk: null }));
    run();
    const t = window.setInterval(run, 45_000);
    return () => { alive = false; window.clearInterval(t); };
  }, []);
  return h;
}

function HealthPill() {
  const h = useHealth();
  const label = h.ok === null ? "Checking system…" : h.ok ? "All components ready" : `Degraded: ${h.degraded.join(", ")}`;
  const tone = h.ok === null ? "text-fg-subtle" : h.ok ? "text-success" : "text-warning";
  return (
    <Tooltip content={<span>{label}{h.chainOk === false && <><br />Audit chain verification FAILED</>}</span>}>
      <a href="#/system" onClick={(e) => { e.preventDefault(); navigate("/system"); }}
        className="hidden items-center gap-2 rounded-full border border-line bg-surface/70 px-3 py-1.5 text-xs font-medium text-fg-muted backdrop-blur hover:text-fg sm:inline-flex"
        aria-label={label}>
        <span className={`live-dot ${tone}`} aria-hidden />
        {h.ok === null ? "Checking" : h.ok ? "System ready" : "Degraded"}
      </a>
    </Tooltip>
  );
}

/* ── Sidebar ─────────────────────────────────────────────────────── */
function isActive(route: Route, to: string, view?: string) {
  const [p, q] = to.split("?");
  if (p === "/") return route.path === "/";
  if (route.path === "/cheques" && p === "/cheques") {
    const rv = route.query.get("view");
    return view ? rv === view : !rv;
  }
  if (p === "/audit") return route.path.startsWith("/audit");
  return route.path === p && !q;
}

function SidebarNav({ s, route, collapsed, onNavigate }: { s: Session; route: Route; collapsed: boolean; onNavigate?: () => void }) {
  return (
    <nav className="flex-1 space-y-5 overflow-y-auto px-3 py-4" aria-label="Primary">
      {NAV[s.role].map((g) => (
        <div key={g.label}>
          <AnimatePresence initial={false}>
            {!collapsed && (
              <motion.p initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.12 }}
                className="mb-1.5 px-3 text-[11px] font-semibold uppercase tracking-[0.08em] text-fg-subtle">{g.label}</motion.p>
            )}
          </AnimatePresence>
          <ul className="space-y-0.5">
            {g.items.map((it) => {
              const active = isActive(route, it.to, it.view);
              const Icon = it.icon;
              const link = (
                <a href={`#${it.to}`} aria-current={active ? "page" : undefined}
                  onClick={(e) => { e.preventDefault(); navigate(it.to); onNavigate?.(); }}
                  className={`group relative flex items-center gap-3 rounded-[9px] px-3 py-2 text-sm font-medium transition-colors duration-150 ${collapsed ? "justify-center" : ""} ${active ? "text-fg" : "text-fg-muted hover:bg-accent-soft hover:text-fg"}`}>
                  {active && (
                    <motion.span layoutId="nav-active" transition={{ type: "spring", stiffness: 480, damping: 40 }}
                      className="absolute inset-0 rounded-[9px] border border-accent/25 bg-accent-soft shadow-[inset_3px_0_0_var(--cc-accent)]" />
                  )}
                  <Icon className={`relative h-[18px] w-[18px] shrink-0 ${active ? "text-accent-text" : ""}`} aria-hidden />
                  {!collapsed && <span className="relative truncate">{it.label}</span>}
                </a>
              );
              return <li key={it.to}>{collapsed ? <Tooltip content={it.label}>{link}</Tooltip> : link}</li>;
            })}
          </ul>
        </div>
      ))}
    </nav>
  );
}

function UserBlock({ s, collapsed }: { s: Session; collapsed: boolean }) {
  return (
    <div className={`flex items-center gap-3 border-t border-line px-4 py-3.5 ${collapsed ? "justify-center px-2" : ""}`}>
      <Avatar name={s.full_name ?? s.username} />
      {!collapsed && (
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold text-fg">{s.full_name ?? s.username}</p>
          <p className="truncate text-xs text-fg-muted">{ROLE_LABEL[s.role]}</p>
        </div>
      )}
    </div>
  );
}

export function Avatar({ name, size = 34 }: { name: string; size?: number }) {
  return (
    <span style={{ width: size, height: size }}
      className="flex shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-accent to-accent-2 text-[13px] font-semibold uppercase text-on-accent ring-2 ring-surface">
      {name.slice(0, 2)}
    </span>
  );
}

/* ── User menu ───────────────────────────────────────────────────── */
function UserMenu({ s, onLogout }: { s: Session; onLogout: () => void }) {
  const { mode, setMode } = useTheme();
  return (
    <Menu label="Account menu" trigger={({ open, toggle, id }) => (
      <button type="button" onClick={toggle} aria-expanded={open} aria-haspopup="menu" aria-controls={open ? id : undefined}
        className="flex items-center gap-2.5 rounded-[10px] py-1 pl-1 pr-2 transition-colors hover:bg-accent-soft">
        <Avatar name={s.full_name ?? s.username} size={32} />
        <span className="hidden text-left leading-tight md:block">
          <span className="block text-sm font-semibold text-fg">{s.full_name ?? s.username}</span>
          <span className="block text-[11px] text-fg-muted">{ROLE_LABEL[s.role]}</span>
        </span>
        <ChevronDown className={`hidden h-4 w-4 text-fg-subtle transition-transform md:block ${open ? "rotate-180" : ""}`} aria-hidden />
      </button>
    )}>
      {(close) => (
        <>
          <div className="mb-1 border-b border-line-soft px-2.5 pb-2.5 pt-1.5">
            <p className="text-sm font-semibold text-fg">{s.full_name ?? s.username}</p>
            <p className="text-xs text-fg-muted">Signed in as {ROLE_LABEL[s.role]}{s.role === "reviewer" ? " (reviewer role)" : ""}</p>
          </div>
          <MenuItem icon={Settings} onSelect={() => { close(); navigate("/settings"); }}>Profile & settings</MenuItem>
          <p className="px-2.5 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-wide text-fg-subtle">Theme</p>
          <MenuItem icon={Sun} checked={mode === "light"} onSelect={() => setMode("light")}>Light — white & green</MenuItem>
          <MenuItem icon={Moon} checked={mode === "dark"} onSelect={() => setMode("dark")}>Dark — black & navy</MenuItem>
          <MenuItem icon={Monitor} checked={mode === "system"} onSelect={() => setMode("system")}>Match system</MenuItem>
          <div className="my-1 border-t border-line-soft" />
          <MenuItem icon={LogOut} danger onSelect={() => { close(); onLogout(); }}>Sign out</MenuItem>
        </>
      )}
    </Menu>
  );
}

/* ── Shell ───────────────────────────────────────────────────────── */
const COLLAPSE_KEY = "chequecheck.sidebar";

export function AppShell({ s, route, onLogout, breadcrumbs, children }: {
  s: Session; route: Route; onLogout: () => void; breadcrumbs: { label: string; to?: string }[]; children: ReactNode;
}) {
  const [collapsed, setCollapsed] = useState(() => { try { return localStorage.getItem(COLLAPSE_KEY) === "1"; } catch { return false; } });
  const [drawer, setDrawer] = useState(false);
  useEffect(() => { try { localStorage.setItem(COLLAPSE_KEY, collapsed ? "1" : "0"); } catch { /* noop */ } }, [collapsed]);
  useEffect(() => { setDrawer(false); }, [route.path]);
  useEffect(() => {
    if (!drawer) return;
    const k = (e: KeyboardEvent) => e.key === "Escape" && setDrawer(false);
    document.addEventListener("keydown", k);
    return () => document.removeEventListener("keydown", k);
  }, [drawer]);

  const brand = (c: boolean) => (
    <div className={`flex h-16 shrink-0 items-center gap-3 border-b border-line px-4 ${c ? "justify-center px-2" : ""}`}>
      <LogoMark />
      {!c && (
        <div className="min-w-0 leading-tight">
          <p className="text-[15px] font-semibold tracking-tight text-fg">ChequeCheck</p>
          <p className="text-[11px] text-fg-subtle">CTS-2010 validation console</p>
        </div>
      )}
    </div>
  );

  return (
    <div className="relative z-10 flex h-screen overflow-hidden">
      {/* Desktop sidebar */}
      <motion.aside animate={{ width: collapsed ? 76 : 264 }} transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}
        className="hidden shrink-0 flex-col border-r border-line bg-sidebar/85 backdrop-blur-xl lg:flex" aria-label="Sidebar">
        {brand(collapsed)}
        <SidebarNav s={s} route={route} collapsed={collapsed} />
        <UserBlock s={s} collapsed={collapsed} />
      </motion.aside>

      {/* Mobile / tablet drawer */}
      <AnimatePresence>
        {drawer && (
          <motion.div className="fixed inset-0 z-50 lg:hidden" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
            <div className="absolute inset-0 bg-[rgba(4,8,16,0.55)]" onClick={() => setDrawer(false)} aria-hidden />
            <motion.aside role="dialog" aria-modal="true" aria-label="Navigation"
              initial={{ x: -300 }} animate={{ x: 0 }} exit={{ x: -300 }} transition={{ duration: 0.24, ease: [0.16, 1, 0.3, 1] }}
              className="relative flex h-full w-[284px] max-w-[85vw] flex-col border-r border-line bg-sidebar shadow-[var(--shadow-overlay)]">
              <button type="button" onClick={() => setDrawer(false)} aria-label="Close navigation" className="btn btn-ghost btn-icon btn-sm absolute right-3 top-4 z-10"><X className="h-4 w-4" /></button>
              {brand(false)}
              <SidebarNav s={s} route={route} collapsed={false} onNavigate={() => setDrawer(false)} />
              <UserBlock s={s} collapsed={false} />
            </motion.aside>
          </motion.div>
        )}
      </AnimatePresence>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-16 shrink-0 items-center gap-2 border-b border-line bg-canvas/70 px-3 backdrop-blur-xl sm:px-5">
          <button type="button" className="btn btn-ghost btn-icon lg:hidden" onClick={() => setDrawer(true)} aria-label="Open navigation"><MenuIcon className="h-5 w-5" /></button>
          <Tooltip content={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
            <button type="button" className="btn btn-ghost btn-icon hidden lg:inline-flex" onClick={() => setCollapsed((c) => !c)}
              aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} aria-expanded={!collapsed}>
              {collapsed ? <PanelLeftOpen className="h-[18px] w-[18px]" /> : <PanelLeftClose className="h-[18px] w-[18px]" />}
            </button>
          </Tooltip>
          <nav aria-label="Breadcrumb" className="min-w-0 flex-1">
            <ol className="flex min-w-0 items-center gap-1.5 text-sm">
              {breadcrumbs.map((b, i) => {
                const last = i === breadcrumbs.length - 1;
                return (
                  <li key={i} className={`flex min-w-0 items-center gap-1.5 ${!last ? "hidden sm:flex" : ""}`}>
                    {i > 0 && <span className="text-fg-subtle" aria-hidden>/</span>}
                    {b.to && !last ? (
                      <a href={`#${b.to}`} onClick={(e) => { e.preventDefault(); navigate(b.to!); }} className="truncate text-fg-muted hover:text-fg">{b.label}</a>
                    ) : (
                      <span className={`truncate ${last ? "font-semibold text-fg" : "text-fg-muted"}`} aria-current={last ? "page" : undefined}>{b.label}</span>
                    )}
                  </li>
                );
              })}
            </ol>
          </nav>
          <div className="flex items-center gap-1.5 sm:gap-2">
            <HealthPill />
            <ThemeToggle />
            <div className="mx-1 hidden h-6 w-px bg-line sm:block" aria-hidden />
            <UserMenu s={s} onLogout={onLogout} />
          </div>
        </header>
        <main id="main" tabIndex={-1} className="min-h-0 flex-1 overflow-y-auto">{children}</main>
      </div>
    </div>
  );
}
