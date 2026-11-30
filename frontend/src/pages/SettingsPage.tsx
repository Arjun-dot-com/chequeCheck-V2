import { Check, Clock, KeyRound, LogOut, Monitor, Moon, ShieldCheck, Sun, X } from "lucide-react";
import { can, session, type Session } from "../api";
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

export default function SettingsPage({ s }: { s: Session }) {
  const { mode, setMode } = useTheme();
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
            <Avatar name={s.username} size={52} />
            <div><p className="text-lg font-semibold text-fg">{s.username}</p><Badge tone="accent">{ROLE_LABEL[s.role]}</Badge></div>
          </div>
          <KeyValue items={[
            { k: "Role", v: ROLE_LABEL[s.role] },
            { k: "Backend role id", v: s.role, mono: true },
            { k: "Session expires", v: exp ? dateTime(new Date(exp).toISOString()) : "—" },
            { k: "Stored in", v: "This browser tab only" },
          ]} />
          <p className="mt-4 text-sm text-fg-muted">{ROLE_BLURB[s.role]}</p>
          {s.role === "reviewer" && <p className="mt-2 text-xs text-fg-subtle">"Receiver" is the display name for the backend's reviewer (maker) role; permissions are unchanged.</p>}
          <p className="mt-2 text-xs text-fg-subtle">Accounts and passwords are managed by the administrator via the server's environment configuration; they cannot be changed here.</p>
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
    </PageContainer>
  );
}
