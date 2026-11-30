import { useState } from "react";
import { motion } from "motion/react";
import { ArrowRight, Eye, EyeOff, KeyRound, Link2, ScanText, ShieldCheck, User, Users } from "lucide-react";
import { api, type Session } from "../api";
import { Button } from "../components/common/Button";
import { InlineAlert, TextInput } from "../components/common/primitives";
import { LogoMark, ThemeToggle } from "../components/layout/Brand";

/** Stylised cheque with field regions being read — purely illustrative, no data. */
function ChequeIllustration() {
  const regions = [
    { x: 330, y: 32, w: 118, h: 26, label: "Date", d: 0.2 },
    { x: 40, y: 78, w: 300, h: 26, label: "Payee", d: 0.5 },
    { x: 40, y: 116, w: 260, h: 26, label: "Amount in words", d: 0.8 },
    { x: 330, y: 112, w: 118, h: 32, label: "₹ Figures", d: 1.1 },
    { x: 330, y: 168, w: 118, h: 34, label: "Signature", d: 1.4 },
    { x: 40, y: 222, w: 408, h: 22, label: "MICR", d: 1.7 },
  ];
  return (
    <div className="relative mx-auto w-full max-w-[520px]" aria-hidden>
      <motion.div initial={{ opacity: 0, y: 16, rotate: -1.5 }} animate={{ opacity: 1, y: 0, rotate: -1.5 }} transition={{ duration: 0.7, ease: "easeOut" }}
        className="rounded-[14px] border border-white/15 bg-white/[0.06] p-2 shadow-2xl backdrop-blur-md">
        <svg viewBox="0 0 488 264" className="w-full">
          <defs>
            <linearGradient id="chq" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#ffffff" stopOpacity="0.95" /><stop offset="1" stopColor="#e9f1fb" stopOpacity="0.92" /></linearGradient>
            <linearGradient id="scan" x1="0" x2="1"><stop offset="0" stopColor="var(--cc-accent)" stopOpacity="0" /><stop offset="0.5" stopColor="var(--cc-accent)" stopOpacity="0.55" /><stop offset="1" stopColor="var(--cc-accent)" stopOpacity="0" /></linearGradient>
          </defs>
          <rect x="4" y="4" width="480" height="256" rx="10" fill="url(#chq)" />
          <text x="40" y="44" fontSize="13" fontWeight="700" fill="#1f3354">FICTIONAL BANK OF INDIA</text>
          <text x="40" y="60" fontSize="8.5" fill="#5f7390">IFSC FBIN0001234 · Demo branch</text>
          {[90, 128].map((y) => <line key={y} x1="40" x2="300" y1={y + 12} y2={y + 12} stroke="#b7c5d9" strokeDasharray="2 3" />)}
          <path d="M60 98 q14 -10 28 0 t28 0 t30 -2 t24 2" stroke="#25456f" strokeWidth="1.6" fill="none" />
          <path d="M60 136 q10 -8 22 0 t22 0 t26 0 t22 -2 t30 2 t24 0" stroke="#25456f" strokeWidth="1.6" fill="none" />
          <path d="M346 190 q12 -18 26 -4 t20 4 q10 -12 22 2 t18 -6" stroke="#25456f" strokeWidth="1.8" fill="none" />
          <text x="44" y="238" fontSize="12" letterSpacing="3" fill="#2a3b55" fontFamily="monospace">⑈812357⑈ 400002005⑆ 004512⑈ 10</text>
          {regions.map((r) => (
            <g key={r.label}>
              <motion.rect x={r.x} y={r.y} width={r.w} height={r.h} rx="3" fill="var(--cc-accent)" fillOpacity="0.08" stroke="var(--cc-accent)" strokeWidth="1.4"
                initial={{ opacity: 0 }} animate={{ opacity: [0, 1, 1] }} transition={{ duration: 0.6, delay: r.d }} />
              <motion.text x={r.x + 3} y={r.y - 4} fontSize="8.5" fontWeight="600" fill="var(--cc-accent)" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: r.d + 0.2 }}>{r.label}</motion.text>
            </g>
          ))}
          <motion.rect y="4" width="70" height="256" fill="url(#scan)" initial={{ x: -70 }} animate={{ x: 490 }}
            transition={{ duration: 3.2, repeat: Infinity, repeatDelay: 2.4, ease: "easeInOut" }} />
        </svg>
      </motion.div>
    </div>
  );
}

const FEATURES = [
  { icon: ScanText, title: "Explainable reading", text: "Every field carries its state, model score where one exists, and how it was read." },
  { icon: ShieldCheck, title: "Rule-based validation", text: "CTS-2010 instrument, account and signature checks — each with a stated reason." },
  { icon: Users, title: "Human oversight", text: "Uncertain cheques go to a receiver; consequential proposals need an independent checker." },
  { icon: Link2, title: "Traceable decisions", text: "A hash-chained audit log records each step for later examination." },
];

export default function LoginPage({ onLogin, expired }: { onLogin: (s: Session) => void; expired: boolean }) {
  const [u, setU] = useState("");
  const [p, setP] = useState("");
  const [show, setShow] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!u.trim() || !p) { setErr("Enter both your username and password."); return; }
    setErr(null); setBusy(true);
    try {
      onLogin(await api.login(u.trim(), p));
    } catch (e2) {
      const status = (e2 as { status?: number }).status;
      setErr(status === 401 ? "Sign-in failed — the username or password is incorrect." : (e2 as Error).message);
    } finally { setBusy(false); }
  }

  return (
    <div className="relative z-10 grid min-h-screen lg:grid-cols-[1.1fr_1fr]">
      {/* Brand panel */}
      <section className="relative hidden overflow-hidden bg-[linear-gradient(150deg,#0b1526_0%,#0f2142_55%,#173a6e_100%)] p-12 text-white lg:flex lg:flex-col dark:bg-[linear-gradient(150deg,#070b14_0%,#0c1830_55%,#14305c_100%)]">
        <div className="pointer-events-none absolute inset-0 opacity-40 [background-image:radial-gradient(rgba(140,170,230,0.25)_1px,transparent_1.2px)] [background-size:24px_24px] [mask-image:radial-gradient(ellipse_at_30%_20%,black,transparent_75%)]" />
        <div className="pointer-events-none absolute -right-24 -top-24 h-96 w-96 rounded-full bg-[radial-gradient(circle,rgba(71,125,235,0.35),transparent_65%)]" />
        <div className="relative flex items-center gap-3">
          <LogoMark size={38} />
          <div><p className="text-lg font-semibold tracking-tight">ChequeCheck</p><p className="text-xs text-white/60">CTS-2010 cheque validation</p></div>
        </div>
        <div className="relative my-auto py-10">
          <motion.h1 initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5 }}
            className="max-w-lg text-[34px] font-semibold leading-tight tracking-tight">
            Read, validate and decide on cheques — <span className="text-[#8fb4ff]">with people in control.</span>
          </motion.h1>
          <p className="mt-3 max-w-md text-[15px] text-white/70">Computer vision reads each Indian CTS-2010 cheque, rules explain every finding, and humans own the uncertain decisions.</p>
          <div className="mt-10"><ChequeIllustration /></div>
        </div>
        <ul className="relative grid grid-cols-2 gap-x-8 gap-y-5">
          {FEATURES.map((f, i) => (
            <motion.li key={f.title} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.3 + i * 0.08 }} className="flex gap-3">
              <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-[9px] bg-white/10"><f.icon className="h-4 w-4 text-[#a9c4ff]" /></span>
              <div><p className="text-sm font-semibold">{f.title}</p><p className="mt-0.5 text-xs leading-relaxed text-white/60">{f.text}</p></div>
            </motion.li>
          ))}
        </ul>
      </section>

      {/* Form panel */}
      <section className="relative flex flex-col px-5 py-6 sm:px-10">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5 lg:invisible"><LogoMark /><span className="font-semibold text-fg">ChequeCheck</span></div>
          <ThemeToggle />
        </div>
        <div className="flex flex-1 items-center justify-center py-10">
          <motion.form onSubmit={submit} noValidate initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.35 }}
            className="card w-full max-w-[400px] p-7 sm:p-8">
            <h2 className="text-2xl font-semibold tracking-tight text-fg">Sign in</h2>
            <p className="mt-1 text-sm text-fg-muted">Use the account issued to you. You'll be taken to the workspace for your role.</p>
            {expired && <InlineAlert tone="warning" className="mt-5" title="Session ended">Your session expired or was signed out. Please sign in again.</InlineAlert>}
            <div className="mt-6 space-y-4">
              <TextInput label="Username" autoComplete="username" autoFocus value={u} onChange={(e) => setU(e.target.value)}
                leading={<User className="h-4 w-4" />} required />
              <TextInput label="Password" type={show ? "text" : "password"} autoComplete="current-password" value={p} onChange={(e) => setP(e.target.value)}
                leading={<KeyRound className="h-4 w-4" />} required
                trailing={<button type="button" onClick={() => setShow((x) => !x)} aria-label={show ? "Hide password" : "Show password"} aria-pressed={show}
                  className="flex h-7 w-7 items-center justify-center rounded-[6px] text-fg-subtle hover:bg-accent-soft hover:text-fg">{show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}</button>} />
            </div>
            {err && <InlineAlert tone="danger" className="mt-4">{err}</InlineAlert>}
            <Button type="submit" size="lg" className="mt-6 w-full" loading={busy} loadingText="Signing in…" iconRight={ArrowRight}>Sign in</Button>
            <p className="mt-5 text-center text-xs text-fg-subtle">Sessions last up to 8 hours and are kept only in this browser tab.</p>
          </motion.form>
        </div>
        <p className="text-center text-xs text-fg-subtle">ChequeCheck V2 · demonstration system using fictional bank data</p>
      </section>
    </div>
  );
}
