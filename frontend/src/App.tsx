import { useEffect, useState } from "react";
import { can, session, type Session } from "./api";
import { NOT_VERIFIED_NOTE } from "./format";
import AuditPage from "./pages/AuditPage";
import ChequePage from "./pages/ChequePage";
import CheckerQueue from "./pages/CheckerQueue";
import HomePage from "./pages/HomePage";
import LoginPage from "./pages/LoginPage";
import ReviewQueue from "./pages/ReviewQueue";
import UploadPage from "./pages/UploadPage";

// Tiny hash router: #/upload, #/cheque/<id>, #/review, #/checker, #/audit/<id?>
function useHash(): string {
  const [h, setH] = useState(location.hash || "#/");
  useEffect(() => {
    const on = () => setH(location.hash || "#/");
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  return h;
}

export default function App() {
  const hash = useHash();
  const [s, setS] = useState<Session | null>(session.get());
  if (!s || hash === "#/login") return <LoginPage onLogin={(x) => { setS(x); location.hash = "#/"; }} />;
  const parts = hash.replace(/^#\//, "").split("/");
  const nav = [
    { href: "#/", label: "Cheques", show: true },
    { href: "#/upload", label: "Upload", show: can.upload(s.role) },
    { href: "#/review", label: "Review queue", show: can.review(s.role) },
    { href: "#/checker", label: "Checker queue", show: can.check(s.role) },
    { href: "#/audit", label: "Audit", show: can.audit(s.role) },
  ];
  let page;
  switch (parts[0]) {
    case "upload": page = <UploadPage />; break;
    case "cheque": page = <ChequePage id={parts[1]} role={s.role} />; break;
    case "review": page = <ReviewQueue />; break;
    case "checker": page = <CheckerQueue />; break;
    case "audit": page = <AuditPage id={parts[1]} />; break;
    default: page = <HomePage />;
  }
  return (
    <div className="min-h-screen flex flex-col">
      <header className="bg-slate-900 text-white">
        <div className="mx-auto max-w-7xl px-4 py-3 flex items-center gap-6">
          <span className="font-semibold">ChequeCheck V2</span>
          <nav className="flex gap-4 text-sm">
            {nav.filter((n) => n.show).map((n) => (
              <a key={n.href} href={n.href} className={`hover:text-white ${hash === n.href ? "text-white" : "text-slate-300"}`}>{n.label}</a>
            ))}
          </nav>
          <span className="ml-auto text-sm text-slate-300">{s.username} ({s.role})</span>
          <button className="text-sm text-slate-300 hover:text-white" onClick={() => { session.clear(); setS(null); }}>Sign out</button>
        </div>
      </header>
      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6">{page}</main>
      <footer className="border-t bg-white text-xs text-slate-500">
        <div className="mx-auto max-w-7xl px-4 py-3">{NOT_VERIFIED_NOTE}</div>
      </footer>
    </div>
  );
}
