import { useState } from "react";
import { api, type ChequeResult, type ReviewEntry } from "../api";
import { CORRECTABLE, FIELD_LABEL, fieldValue, rupeesToPaise } from "../format";
import { Button, Card, ErrorBox } from "./ui";

type Row = { value: string; reason: string };

function current(r: ChequeResult, field: string): string {
  if (field === "cheque_number") {
    const m = r.fields.micr_line?.value as Record<string, string> | null;
    return m?.cheque_number ?? "—";
  }
  return fieldValue(field, r.fields[field]?.value);
}

export function ReviewForm({ r, onDone }: { r: ChequeResult; onDone: () => void }) {
  const [rows, setRows] = useState<Record<string, Row>>({});
  const [proposed, setProposed] = useState("APPROVED");
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (f: string, k: keyof Row, v: string) =>
    setRows((o) => ({ ...o, [f]: { ...(o[f] ?? { value: "", reason: "" }), [k]: v } }));

  async function submit() {
    setErr(null);
    const corrections: { field: string; value: string; reason: string }[] = [];
    for (const [field, row] of Object.entries(rows)) {
      if (!row.value.trim()) continue;
      if (row.reason.trim().length < 3) return setErr(`${FIELD_LABEL[field] ?? field}: every correction needs a reason`);
      let value = row.value.trim();
      if (field === "amount_words" || field === "amount_figures") {
        const p = rupeesToPaise(value);
        if (!p) return setErr(`${FIELD_LABEL[field]}: enter rupees like 125000 or 1,25,000.50`);
        value = p;
      }
      corrections.push({ field, value, reason: row.reason.trim() });
    }
    if (reason.trim().length < 3) return setErr("Give a reason for the proposed outcome");
    setBusy(true);
    try {
      const res = await api.submitReview(r.id, { corrections, proposed_outcome: proposed, reason: reason.trim() });
      alert(res.checker_required ? `Proposal submitted — a checker must confirm it (system decision after corrections: ${res.system_decision_after_corrections}).`
        : `Final outcome recorded: ${res.final_outcome}`);
      onDone();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }

  return (
    <Card title="Review — correct fields and propose an outcome">
      <p className="mb-3 text-xs text-slate-500">Leave a value empty to keep the system reading. Amounts are entered in rupees and stored as integer paise. Corrections create a new version; the original readings are kept.</p>
      <table className="w-full text-sm">
        <thead><tr className="text-left text-xs text-slate-500"><th>Field</th><th>Current</th><th>Corrected value</th><th>Reason (required)</th></tr></thead>
        <tbody>
          {CORRECTABLE.map((f) => (
            <tr key={f} className="border-t border-slate-100">
              <td className="py-1 pr-2">{FIELD_LABEL[f] ?? "Cheque number"}</td>
              <td className="pr-2 font-mono text-xs">{current(r, f)}</td>
              <td className="pr-2"><input className="w-full rounded border px-2 py-1 text-sm" placeholder={f === "date" ? "YYYY-MM-DD" : f.startsWith("amount") ? "rupees" : ""}
                value={rows[f]?.value ?? ""} onChange={(e) => set(f, "value", e.target.value)} /></td>
              <td><input className="w-full rounded border px-2 py-1 text-sm" value={rows[f]?.reason ?? ""} onChange={(e) => set(f, "reason", e.target.value)} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="mt-4 flex flex-wrap items-end gap-3">
        <label className="text-sm">Proposed outcome
          <select className="ml-2 rounded border px-2 py-1" value={proposed} onChange={(e) => setProposed(e.target.value)}>
            <option>APPROVED</option><option>REJECTED</option><option>ON_HOLD</option>
          </select>
        </label>
        <input className="min-w-64 flex-1 rounded border px-2 py-1 text-sm" placeholder="Reason for the proposed outcome" value={reason} onChange={(e) => setReason(e.target.value)} />
        <Button onClick={submit} disabled={busy}>Submit review</Button>
      </div>
      <div className="mt-2"><ErrorBox error={err} /></div>
    </Card>
  );
}

export function CheckerPanel({ r, history, onDone }: { r: ChequeResult; history: ReviewEntry[]; onDone: () => void }) {
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const proposal = [...history].reverse().find((h) => h.action === "propose");
  const p = (proposal?.payload ?? {}) as { corrections?: Record<string, { value: unknown; reason: string }>; reason?: string; system_decision_after_corrections?: string };
  async function act(action: "approve" | "reject") {
    setErr(null);
    if (reason.trim().length < 3) return setErr("Give a reason");
    try { await api.check(r.id, action, reason.trim()); onDone(); } catch (e) { setErr((e as Error).message); }
  }
  return (
    <Card title="Checker — confirm or send back the reviewer's proposal">
      <div className="text-sm">Proposed <b>{r.review.proposed_outcome}</b> by <b>{proposal?.by}</b>: {p.reason}</div>
      <div className="text-xs text-slate-500">System decision after the corrections: {p.system_decision_after_corrections}</div>
      {p.corrections && Object.keys(p.corrections).length > 0 && (
        <ul className="mt-2 list-disc pl-5 text-sm">
          {Object.entries(p.corrections).map(([f, c]) => <li key={f}>{FIELD_LABEL[f] ?? f}: <span className="font-mono">{String(c.value)}</span> — {c.reason}</li>)}
        </ul>
      )}
      <div className="mt-3 flex gap-2">
        <input className="flex-1 rounded border px-2 py-1 text-sm" placeholder="Reason" value={reason} onChange={(e) => setReason(e.target.value)} />
        <Button onClick={() => act("approve")}>Approve proposal</Button>
        <Button kind="danger" onClick={() => act("reject")}>Send back</Button>
      </div>
      <div className="mt-2"><ErrorBox error={err} /></div>
    </Card>
  );
}
