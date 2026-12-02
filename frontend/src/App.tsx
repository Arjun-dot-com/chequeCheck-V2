import { Suspense, lazy, useCallback, useEffect, useState, type ReactNode } from "react";
import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { Lock } from "lucide-react";
import { SESSION_EXPIRED_EVENT, can, session, type Role, type Session } from "./api";
import { ROLE_LABEL, shortId } from "./format";
import { PAGE_TITLE } from "./lib/roles";
import { navigate, useRoute, type Route } from "./lib/router";
import { AppShell } from "./components/layout/AppShell";
import { AmbientBackground } from "./components/layout/Brand";
import { PageContainer } from "./components/layout/Page";
import { Button } from "./components/common/Button";
import { EmptyState, Skeleton } from "./components/common/primitives";
import LoginPage from "./pages/LoginPage";

const Dashboard = lazy(() => import("./pages/dashboards/Dashboard"));
const UploadPage = lazy(() => import("./pages/UploadPage"));
const ChequesPage = lazy(() => import("./pages/ChequesPage"));
const ChequePage = lazy(() => import("./pages/ChequePage"));
const ReviewQueuePage = lazy(() => import("./pages/ReviewQueuePage"));
const CheckerQueuePage = lazy(() => import("./pages/CheckerQueuePage"));
const AuditLogPage = lazy(() => import("./pages/AuditLogPage"));
const ChequeAuditPage = lazy(() => import("./pages/ChequeAuditPage"));
const SystemPage = lazy(() => import("./pages/SystemPage"));
const AccountsPage = lazy(() => import("./pages/AccountsPage"));
const SettingsPage = lazy(() => import("./pages/SettingsPage"));
const UsersPage = lazy(() => import("./pages/UsersPage"));

type Resolved = { key: string; crumbs: { label: string; to?: string }[]; allowed: boolean; node: ReactNode };

/** Maps a route to a page. `allowed` hides pages the role cannot use; the server still enforces every call. */
function resolve(route: Route, s: Session): Resolved {
  const [a, b] = route.parts;
  const home = { label: "Home", to: "/" };
  const r = s.role;
  switch (a) {
    case undefined: return { key: "/", crumbs: [{ label: "Dashboard" }], allowed: true, node: <Dashboard s={s} /> };
    case "upload": return { key: "/upload", crumbs: [home, { label: PAGE_TITLE["/upload"] }], allowed: can.upload(r), node: <UploadPage /> };
    case "cheques": return { key: "/cheques", crumbs: [home, { label: "Cheques" }], allowed: true, node: <ChequesPage s={s} view={route.query.get("view")} /> };
    case "cheque":
      return { key: `/cheque/${b}`, crumbs: [home, { label: "Cheques", to: "/cheques" }, { label: `Cheque ${shortId(b ?? "")}` }], allowed: !!b,
        node: <ChequePage key={b} id={b!} s={s} /> };
    case "review": return { key: "/review", crumbs: [home, { label: PAGE_TITLE["/review"] }], allowed: can.review(r), node: <ReviewQueuePage /> };
    case "checker": return { key: "/checker", crumbs: [home, { label: PAGE_TITLE["/checker"] }], allowed: can.check(r), node: <CheckerQueuePage s={s} /> };
    case "audit":
      return b
        ? { key: `/audit/${b}`, crumbs: [home, { label: "Audit log", to: "/audit" }, { label: `Cheque ${shortId(b)}` }], allowed: can.audit(r), node: <ChequeAuditPage key={b} id={b} /> }
        : { key: "/audit", crumbs: [home, { label: "Audit log" }], allowed: can.audit(r), node: <AuditLogPage /> };
    case "system": return { key: "/system", crumbs: [home, { label: PAGE_TITLE["/system"] }], allowed: r === "bank_admin" || r === "auditor", node: <SystemPage s={s} /> };
    case "accounts": return { key: "/accounts", crumbs: [home, { label: PAGE_TITLE["/accounts"] }], allowed: can.admin(r), node: <AccountsPage /> };
    case "users": return { key: "/users", crumbs: [home, { label: PAGE_TITLE["/users"] }], allowed: can.usersRead(r), node: <UsersPage s={s} /> };
    case "settings": return { key: "/settings", crumbs: [home, { label: PAGE_TITLE["/settings"] }], allowed: true, node: <SettingsPage s={s} /> };
    default: return { key: "404", crumbs: [home, { label: "Not found" }], allowed: true, node: <NotFound /> };
  }
}

function NotFound() {
  return <PageContainer><div className="card"><EmptyState title="Page not found" description="The address does not match any page in ChequeCheck." action={<Button onClick={() => navigate("/")}>Go to dashboard</Button>} /></div></PageContainer>;
}
function Forbidden({ role }: { role: Role }) {
  return (
    <PageContainer>
      <div className="card"><EmptyState icon={Lock} title="Not available for your role"
        description={`The ${ROLE_LABEL[role]} role does not have access to this area. The server enforces the same restriction.`}
        action={<Button onClick={() => navigate("/")}>Back to dashboard</Button>} /></div>
    </PageContainer>
  );
}
function PageFallback() {
  return (
    <PageContainer>
      <Skeleton className="mb-3 h-4 w-28" /><Skeleton className="mb-8 h-8 w-72" />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-28 rounded-[12px]" />)}</div>
      <Skeleton className="mt-6 h-72 rounded-[12px]" />
    </PageContainer>
  );
}

export default function App() {
  const route = useRoute();
  const [s, setS] = useState<Session | null>(() => session.get());
  const [expired, setExpired] = useState(false);

  useEffect(() => {
    const on = () => { setS(null); setExpired(true); };
    addEventListener(SESSION_EXPIRED_EVENT, on);
    return () => removeEventListener(SESSION_EXPIRED_EVENT, on);
  }, []);
  // Proactively end the session when the JWT expires, even if the user is idle.
  useEffect(() => {
    if (!s) return;
    const exp = session.expiresAt();
    if (!exp) return;
    const t = window.setTimeout(() => { session.clear(); setS(null); setExpired(true); }, Math.max(0, exp - Date.now()));
    return () => window.clearTimeout(t);
  }, [s]);

  const logout = useCallback(() => { session.clear(); setS(null); setExpired(false); navigate("/"); }, []);

  if (!s) {
    return (
      <MotionConfig reducedMotion="user">
        <AmbientBackground />
        <LoginPage expired={expired} onLogin={(x) => { session.set(x); setExpired(false); setS(x); }} />
      </MotionConfig>
    );
  }

  const page = resolve(route, s);
  return (
    <MotionConfig reducedMotion="user">
      <AmbientBackground />
      <a href="#main" onClick={(e) => { e.preventDefault(); document.getElementById("main")?.focus(); }}
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[90] focus:rounded-md focus:bg-accent focus:px-3 focus:py-2 focus:text-on-accent">Skip to content</a>
      <AppShell s={s} route={route} onLogout={logout} breadcrumbs={page.crumbs}>
        <AnimatePresence mode="wait" initial={false}>
          <motion.div key={page.key} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}>
            <Suspense fallback={<PageFallback />}>{page.allowed ? page.node : <Forbidden role={s.role} />}</Suspense>
          </motion.div>
        </AnimatePresence>
      </AppShell>
    </MotionConfig>
  );
}
