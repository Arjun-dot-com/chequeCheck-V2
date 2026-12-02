import { useMemo, useState } from "react";
import { Activity, Check, Clock, KeyRound, LogOut, Monitor, Moon, ShieldCheck, Sun, X } from "lucide-react";
import { api, can, session, type Session } from "../api";
import { useAsync } from "../hooks/useAsync";
import { useToast } from "../context/ToastContext";
import { ActivityTable } from "./UsersPage";
import { CopyButton, InlineAlert, TextInput } from "../components/common/primitives";
import { ROLE_BLURB, ROLE_LABEL, dateTime } from "../format";
import { useTheme, type ThemeMode } from "../context/ThemeContext";
import { useMedia } from "../hooks/useMedia";
import { PageContainer, PageHeader } from "../components/layout/Page";
import { Badge, Card, KeyValue } from "../components/common/primitives";
import { Button } from "../components/common/Button";
import { Avatar } from "../components/layout/AppShell";

const THEMES: { key: ThemeMode; label: string; desc: string; icon: typeof Sun; swatch: string[] }[] = [
  { key: "light", label: "Light", desc: "White & green", icon: Sun, swatch: ["#F7FAF8", "#FFFFFF", "#188653", "#17251D"] },
  { key: "dark", label: "Dark", desc: "Black & navy", icon: Moon, swatch: ["#080B12", "#111C2E", "#477DEB", "#F1F5FC"] },
  { key: "system", label: "System", desc: "Follow your device", icon: Monitor, swatch: ["#F7FAF8", "#080B12", "#188653", "#477DEB"] },
];

function PasswordChange() {
  const { toast } = useToast();
  const [cur, setCur] = useState(""), [next, setNext] = useState(""), [conf, setConf] = useState("");
  const [busy, setBusy] = useState(false), [err, setErr] = useState<string | null>(null);
  async function go() {
    setBusy(true); setErr(null);
    try { await api.changeMyPassword(cur, next); setCur(""); setNext(""); setConf(""); toast("success", "Password changed", "Recorded in the audit log"); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <div className="mt-5 space-y-2.5 border-t border-line-soft pt-4">
      <p className="text-sm font-semibold text-fg">Change password</p>
      <TextInput label="Current password" type="password" value={cur} onChange={(e) => setCur(e.target.value)} autoComplete="current-password" />
      <div className="grid gap-2.5 sm:grid-cols-2">
        <TextInput label="New password" type="password" hint="At least 10 characters" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" />
        <TextInput label="Confirm" type="password" error={conf && conf !== next ? "Does not match" : undefined} value={conf} onChange={(e) => setConf(e.target.value)} autoComplete="new-password" />
      </div>
      {err && <InlineAlert tone="danger">{err}</InlineAlert>}
      <Button size="sm" variant="secondary" icon={KeyRound} onClick={go} loading={busy} disabled={!cur || next.length < 10 || next !== conf}>Update password</Button>
    </div>
  );
}

export default function SettingsPage({ s }: { s: Session }) {
  const { mode, setMode } = useTheme();
  const me = useAsync(() => api.me(), []);
  const mine = useAsync(() => api.myActivity(100), []);
  const noUsers = useMemo(() => new Map(), []);
  const p = me.data;
  const reduced = useMedia("(prefers-reduced-motion: reduce)");
  const exp = session.expiresAt();
  const perms = [
    { label: "View cheques, images and PDF reports", ok: true },
    { label: "Upload cheques", ok: can.upload(s.role) },
    { label: "Correct readings and propose decisions (maker)", ok: can.review(s.role) },
    { label: "Approve or return proposals (checker)", ok: can.check(s.role) },
    { label: "View audit log", ok: can.audit(s.role) },
    { label: "Re-run & compare decisions", ok: can.admin(s.role) },
  ];
  return (
    <PageContainer>
      <PageHeader title="Profile & settings" description="Your account, session and display preferences." />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <Card title="Profile" icon={KeyRound}>
          <div className="mb-5 flex items-center gap-4">
            <Avatar name={p?.full_name ?? s.full_name ?? s.username} size={52} />
            <div><p className="text-lg font-semibold text-fg">{p?.full_name ?? s.full_name ?? s.username}</p><Badge tone="accent">{ROLE_LABEL[s.role]}</Badge></div>
          </div>
          {p?.kind === "shared_role" && <InlineAlert tone="warning" className="mb-4" title="Shared role account">You are signed in with a shared role account. Your actions are recorded under the account "{p.username}", not under your name. Ask a Bank Admin for an individual account.</InlineAlert>}
          <KeyValue items={[
            { k: "Full name", v: p?.full_name ?? "—" },
            { k: "User ID", v: p ? <span className="flex items-center gap-1 font-mono text-xs">{p.user_id}<CopyButton value={p.user_id} label="Copy user ID" /></span> : "…" },
            { k: "Username", v: s.username, mono: true },
            { k: "Email", v: p?.email ?? "not provided" },
            { k: "Role", v: ROLE_LABEL[s.role] },
            { k: "Account status", v: p?.status ?? "…" },
            { k: "Last sign-in", v: p?.last_login_at ? dateTime(p.last_login_at) : "—" },
            { k: "Session expires", v: exp ? dateTime(new Date(exp).toISOString()) : "—" },
          ]} />
          <p className="mt-4 text-sm text-fg-muted">{ROLE_BLURB[s.role]}</p>
          {s.role === "reviewer" && <p className="mt-2 text-xs text-fg-subtle">"Receiver" is the display name for the backend's reviewer (maker) role; permissions are unchanged.</p>}
          <p className="mt-2 text-xs text-fg-subtle">Your name, role and status are managed by a Bank Admin in the Users tab. Every change is recorded in the audit log.</p>
          {p?.kind === "individual" && <PasswordChange />}
          <Button className="mt-5" variant="danger-soft" icon={LogOut} onClick={() => { session.clear(); location.reload(); }}>Sign out</Button>
        </Card>
        <div className="space-y-6">
          <Card title="Appearance" icon={Sun}>
            <div role="radiogroup" aria-label="Theme" className="grid grid-cols-3 gap-3">
              {THEMES.map((t) => {
                const on = mode === t.key;
                return (
                  <button key={t.key} type="button" role="radio" aria-checked={on} onClick={() => setMode(t.key)}
                    className={`card-interactive rounded-[12px] border p-3 text-left ${on ? "border-accent shadow-[0_0_0_3px_var(--cc-accent-soft)]" : "border-line"}`}>
                    <div className="mb-2.5 flex h-12 overflow-hidden rounded-[8px] border border-line">{t.swatch.map((c) => <span key={c} className="flex-1" style={{ background: c }} />)}</div>
                    <p className="flex items-center gap-1.5 text-sm font-semibold text-fg"><t.icon className="h-4 w-4" />{t.label}{on && <Check className="ml-auto h-4 w-4 text-accent-text" />}</p>
                    <p className="text-xs text-fg-muted">{t.desc}</p>
                  </button>
                );
              })}
            </div>
            <p className="mt-4 flex items-center gap-2 text-xs text-fg-muted"><Clock className="h-3.5 w-3.5" />
              Reduced motion is {reduced ? "ON — ambient movement and decorative animation are disabled" : "off (follows your operating-system setting)"}.</p>
          </Card>
          <Card title="What your role can do" icon={ShieldCheck} subtitle="Enforced by the server on every request">
            <ul className="space-y-2">
              {perms.map((p) => (
                <li key={p.label} className="flex items-center gap-2.5 text-sm">
                  {p.ok ? <Check className="h-4 w-4 text-success" aria-label="Allowed" /> : <X className="h-4 w-4 text-fg-subtle" aria-label="Not allowed" />}
                  <span className={p.ok ? "text-fg" : "text-fg-subtle"}>{p.label}</span>
                </li>
              ))}
            </ul>
          </Card>
        </div>
      </div>
      <Card className="mt-6" title="My recent activity" subtitle="Actions recorded under your user ID (read-only; history cannot be edited)" icon={Activity} bodyClassName="">
        <ActivityTable caption="My recent activity" rows={mine.data} loading={mine.loading} error={mine.error} onRetry={mine.reload} users={noUsers} hidePerson />
      </Card>
    </PageContainer>
  );
}
