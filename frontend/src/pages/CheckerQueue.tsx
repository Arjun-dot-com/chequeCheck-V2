import { useEffect, useState } from "react";
import { api } from "../api";
import { Card, ErrorBox, shortId } from "../components/ui";
import { rupees } from "../format";

export default function CheckerQueue() {
  const [rows, setRows] = useState<Awaited<ReturnType<typeof api.checkerQueue>>>([]);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.checkerQueue().then(setRows).catch((e) => setErr(e.message)); }, []);
  return (
    <Card title="Checker queue — proposals awaiting a second person">
      <ErrorBox error={err} />
      <table className="w-full text-sm">
        <thead><tr className="text-left text-xs text-slate-500"><th className="py-1">Cheque</th><th>Proposed</th><th>By</th><th>Amount</th><th>Reviewer's reason</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id} className="border-t border-slate-100">
              <td className="py-1"><a className="font-mono text-sky-700 hover:underline" href={`#/cheque/${r.id}`}>{shortId(r.id)}</a></td>
              <td className="font-semibold">{r.proposed_outcome}</td><td>{r.proposed_by ?? "—"}</td><td>{rupees(r.amount_paise)}</td>
              <td className="text-xs text-slate-600">{String((r.proposal as { reason?: string }).reason ?? "")}</td>
            </tr>
          ))}
          {!rows.length && <tr><td colSpan={5} className="py-3 text-slate-500">No proposals waiting.</td></tr>}
        </tbody>
      </table>
    </Card>
  );
}
