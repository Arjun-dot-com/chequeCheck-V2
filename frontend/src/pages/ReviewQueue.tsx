import { useEffect, useState } from "react";
import { api } from "../api";
import { Card, ErrorBox, shortId } from "../components/ui";
import { rupees } from "../format";

export default function ReviewQueue() {
  const [rows, setRows] = useState<Awaited<ReturnType<typeof api.reviewQueue>>>([]);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.reviewQueue().then(setRows).catch((e) => setErr(e.message)); }, []);
  return (
    <Card title="Review queue — flagged for review, oldest first">
      <ErrorBox error={err} />
      <table className="w-full text-sm">
        <thead><tr className="text-left text-xs text-slate-500"><th className="py-1">Cheque</th><th>Received</th><th>Mode</th><th>Amount (read)</th><th>Why</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id} className="border-t border-slate-100 align-top">
              <td className="py-1"><a className="font-mono text-sky-700 hover:underline" href={`#/cheque/${r.id}`}>{shortId(r.id)}</a></td>
              <td>{r.created_at.replace("T", " ").slice(0, 19)}</td><td>{r.mode}</td><td>{rupees(r.amount_paise)}</td>
              <td className="text-xs text-slate-600">{r.reasons.join(" · ")}</td>
            </tr>
          ))}
          {!rows.length && <tr><td colSpan={5} className="py-3 text-slate-500">Nothing waiting for review.</td></tr>}
        </tbody>
      </table>
    </Card>
  );
}
