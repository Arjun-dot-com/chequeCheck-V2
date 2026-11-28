import { useState } from "react";
import { api, session, type Session } from "../api";
import { Button, ErrorBox, Input } from "../components/ui";
import { ThemeToggle } from "../App";
import { Shield, Eye, EyeOff } from "lucide-react";

export default function LoginPage({ onLogin }: { onLogin: (s: Session) => void }) {
  const [u, setU] = useState("");
  const [p, setP] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    setBusy(true);
    try {
      const s = await api.login(u, p);
      session.set(s);
      onLogin(s);
    } catch {
      setErr("Sign-in failed — check your username and password");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="relative flex min-h-screen items-center justify-center bg-surface px-4">
      <div className="absolute top-4 right-4">
        <ThemeToggle />
      </div>

      <div className="w-full max-w-sm">
        <form onSubmit={submit} className="rounded-[var(--radius-xl)] border border-border bg-surface-raised p-8 shadow-[var(--shadow-raised)] space-y-5">
          {/* Logo + tagline */}
          <div className="flex flex-col items-center gap-3 mb-2">
            <div className="flex h-12 w-12 items-center justify-center rounded-[var(--radius-lg)] bg-brand-600 text-white shadow-sm">
              <Shield className="h-6 w-6" aria-hidden />
            </div>
            <div className="text-center">
              <h1 className="text-xl font-bold text-foreground">ChequeCheck V2</h1>
              <p className="text-sm text-foreground-muted mt-1">Indian CTS-2010 cheque review assistant</p>
            </div>
          </div>

          <Input
            label="Username"
            placeholder="e.g. uploader, reviewer, bank_admin"
            autoComplete="username"
            value={u}
            onChange={(e) => setU(e.target.value)}
            required
          />

          <div className="space-y-1">
            <label className="block text-sm font-medium text-foreground">Password</label>
            <div className="relative">
              <Input
                placeholder="Password"
                type={showPw ? "text" : "password"}
                autoComplete="current-password"
                value={p}
                onChange={(e) => setP(e.target.value)}
                className="pr-10"
                required
              />
              <button
                type="button"
                onClick={() => setShowPw(!showPw)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-foreground-subtle hover:text-foreground transition-colors p-1 rounded focus-ring cursor-pointer"
                aria-label={showPw ? "Hide password" : "Show password"}>
                {showPw ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </div>

          <Button type="submit" disabled={busy} className="w-full">
            {busy ? "Signing in…" : "Sign in"}
          </Button>

          <ErrorBox error={err} />
        </form>

        <p className="mt-4 text-center text-xs text-foreground-subtle">
          Operations console · CTS-2010 review assistant
        </p>
      </div>
    </div>
  );
}
