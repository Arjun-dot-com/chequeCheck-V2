import { useState } from "react";
import { api, session, type Session } from "../api";
import { Button, ErrorBox } from "../components/ui";

export default function LoginPage({ onLogin }: { onLogin: (s: Session) => void }) {
  const [u, setU] = useState("");
  const [p, setP] = useState("");
  const [err, setErr] = useState<string | null>(null);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    try { const s = await api.login(u, p); session.set(s); onLogin(s); } catch { setErr("Sign-in failed"); }
  }
  return (
    <div className="flex min-h-screen items-center justify-center">
      <form onSubmit={submit} className="w-80 space-y-3 rounded-lg border bg-white p-6 shadow-sm">
        <h1 className="text-lg font-semibold">ChequeCheck V2</h1>
        <input className="w-full rounded border px-3 py-2" placeholder="username" autoComplete="username" value={u} onChange={(e) => setU(e.target.value)} />
        <input className="w-full rounded border px-3 py-2" placeholder="password" type="password" autoComplete="current-password" value={p} onChange={(e) => setP(e.target.value)} />
        <Button type="submit">Sign in</Button>
        <ErrorBox error={err} />
      </form>
    </div>
  );
}
