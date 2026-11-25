import { useEffect, useState } from "react";
import { api } from "../api";
import { Card, ErrorBox, shortId } from "../components/ui";

export default function HomePage() {
  const [rows, setRows] = useState<Awaited<ReturnType<typeof api.list>>>([]);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.list().then(setRows).catch((e) => setErr(e.message)); }, []);
  return (
    <Card title="Recent cheques">
      <ErrorBox error={err} />
      <table className="w-full text-sm">
        <thead><tr className="text-left text-xs text-slate-500"><th className="py-1">Id</th><th>Received</th><th>Mode</th><th>Stage</th><th>Final (human)</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id} className="border-t border-slate-100">
              <td className="py-1"><a className="font-mono text-sky-700 hover:underline" href={`#/cheque/${r.id}`}>{shortId(r.id)}</a></td>
              <td>{r.created_at.replace("T", " ").slice(0, 19)}</td><td>{r.mode}</td><td>{r.stage}</td><td>{r.final_outcome ?? "—"}</td>
            </tr>
          ))}
          {!rows.length && <tr><td colSpan={5} className="py-3 text-slate-500">No cheques yet.</td></tr>}
        </tbody>
      </table>
    </Card>
  );
}
