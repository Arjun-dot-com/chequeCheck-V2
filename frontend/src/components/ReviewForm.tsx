import { useState } from "react";
import { api, type ChequeResult, type ReviewEntry } from "../api";
import { CORRECTABLE, FIELD_LABEL, fieldValue, rupeesToPaise } from "../format";
import { Badge, Button, Card, Dialog, ErrorBox, Input, Select } from "./ui";
import { Send, ArrowRight, Pencil } from "lucide-react";
import { useToast } from "../ToastContext";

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
  const [confirmOpen, setConfirmOpen] = useState(false);
  const { toast } = useToast();

  const set = (f: string, k: keyof Row, v: string) =>
    setRows((o) => ({ ...o, [f]: { ...(o[f] ?? { value: "", reason: "" }), [k]: v } }));

  const changedFields = Object.entries(rows).filter(([, row]) => row.value.trim().length > 0);
  const hasCorrections = changedFields.length > 0;

  function validate(): boolean {
    setErr(null);
    for (const [field, row] of changedFields) {
      if (row.reason.trim().length < 3) {
        setErr(`${FIELD_LABEL[field] ?? field}: every correction needs a reason (at least 3 characters)`);
        return false;
      }
      if (field === "amount_words" || field === "amount_figures") {
        const p = rupeesToPaise(row.value.trim());
        if (!p) {
          setErr(`${FIELD_LABEL[field]}: enter rupees like 125000 or 1,25,000.50`);
          return false;
        }
      }
    }
    if (reason.trim().length < 3) {
      setErr("Give a reason for the proposed outcome (at least 3 characters)");
      return false;
    }
    return true;
  }

  function handleFormSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (validate()) setConfirmOpen(true);
  }

  async function confirmed() {
    setConfirmOpen(false);
    setBusy(true);
    setErr(null);
    try {
      const corrections: { field: string; value: string; reason: string }[] = [];
      for (const [field, row] of changedFields) {
        let value = row.value.trim();
        if (field === "amount_words" || field === "amount_figures") {
          value = rupeesToPaise(value)!;
        }
        corrections.push({ field, value, reason: row.reason.trim() });
      }
      const res = await api.submitReview(r.id, { corrections, proposed_outcome: proposed, reason: reason.trim() });
      toast("success", res.checker_required
        ? `Proposal submitted — awaiting checker confirmation (system after corrections: ${res.system_decision_after_corrections}).`
        : `Final outcome recorded: ${res.final_outcome}`);
      onDone();
    } catch (e) {
      const msg = (e as Error).message;
      setErr(msg);
      toast("error", msg);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Card title="Review — correct fields and propose an outcome"
        right={hasCorrections ? (
          <Badge className="bg-brand-100 text-brand-800 dark:bg-brand-900 dark:text-brand-200">
            <Pencil className="h-3 w-3" /> {changedFields.length} modified
          </Badge>
        ) : undefined}>
        <form onSubmit={handleFormSubmit} className="space-y-4">
          <p className="text-xs text-foreground-muted">
            Leave a value empty to keep the system reading. Amounts are entered in rupees and stored as integer paise. Corrections create a new version; original readings are preserved.
          </p>

          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-foreground-muted border-b border-border">
                  <th className="py-2 pr-3 font-medium">Field</th>
                  <th className="py-2 pr-3 font-medium">Current reading</th>
                  <th className="py-2 pr-3 font-medium">Corrected value</th>
                  <th className="py-2 font-medium">Reason (required)</th>
                </tr>
              </thead>
              <tbody>
                {CORRECTABLE.map((f) => {
                  const isChanged = !!rows[f]?.value.trim();
                  const label = FIELD_LABEL[f] ?? "Cheque number";
                  return (
                    <tr key={f} className={`border-t border-border-muted transition-colors ${isChanged ? "bg-brand-50/70 dark:bg-brand-950/60" : ""}`}>
                      <td className="py-2 pr-3 align-middle">
                        <div className="flex items-center gap-1.5">
                          <span className="font-medium text-foreground">{label}</span>
                          {isChanged && (
                            <Badge className="bg-brand-100 text-brand-800 dark:bg-brand-900 dark:text-brand-200 text-[10px] px-1.5 py-0">
                              changed
                            </Badge>
                          )}
                        </div>
                      </td>
                      <td className="py-2 pr-3 font-mono font-tabular text-xs text-foreground-muted align-middle">{current(r, f)}</td>
                      <td className="py-2 pr-3 align-middle">
                        <Input
                          aria-label={`Corrected ${label}`}
                          placeholder={f === "date" ? "YYYY-MM-DD" : f.startsWith("amount") ? "rupees (e.g. 25,000)" : ""}
                          value={rows[f]?.value ?? ""}
                          onChange={(e) => set(f, "value", e.target.value)}
                          className={isChanged ? "border-brand-500" : ""}
                        />
                      </td>
                      <td className="py-2 align-middle">
                        <Input
                          aria-label={`Reason for correcting ${label}`}
                          placeholder={isChanged ? "Required reason…" : "Optional unless changed"}
                          value={rows[f]?.reason ?? ""}
                          onChange={(e) => set(f, "reason", e.target.value)}
                          required={isChanged}
                        />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="flex flex-wrap items-end gap-3 border-t border-border pt-4">
            <Select label="Proposed outcome" value={proposed} onChange={(e) => setProposed(e.target.value)} className="w-auto min-w-[150px]">
              <option value="APPROVED">APPROVED</option>
              <option value="REJECTED">REJECTED</option>
              <option value="ON_HOLD">ON_HOLD</option>
            </Select>
            <div className="flex-1 min-w-[200px]">
              <Input label="Outcome reason (required)" placeholder="Reason for the proposed outcome" value={reason} onChange={(e) => setReason(e.target.value)} />
            </div>
            <Button type="submit" disabled={busy}>
              <Send className="h-4 w-4" /> Submit review
            </Button>
          </div>
          <ErrorBox error={err} />
        </form>
      </Card>

      <Dialog open={confirmOpen} onClose={() => setConfirmOpen(false)} title="Confirm review submission">
        <div className="space-y-3 text-sm">
          <p className="text-foreground">You are proposing <strong>{proposed}</strong> for this cheque.</p>
          {hasCorrections && (
            <div className="rounded-[var(--radius-md)] border border-border bg-surface-sunken p-3 space-y-1">
              <p className="text-xs font-medium text-foreground-muted">Field corrections ({changedFields.length}):</p>
              {changedFields.map(([f, row]) => (
                <div key={f} className="text-xs text-foreground">
                  <strong>{FIELD_LABEL[f] ?? f}</strong>: <span className="font-mono">{row.value}</span> — <span className="text-foreground-muted">{row.reason}</span>
                </div>
              ))}
            </div>
          )}
          <p className="text-foreground-muted">Reason: {reason}</p>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" onClick={() => setConfirmOpen(false)}>Cancel</Button>
            <Button onClick={confirmed} disabled={busy}>
              {busy ? "Submitting…" : "Confirm & submit"}
            </Button>
          </div>
        </div>
      </Dialog>
    </>
  );
}

export function CheckerPanel({ r, history, onDone }: { r: ChequeResult; history: ReviewEntry[]; onDone: () => void }) {
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmAction, setConfirmAction] = useState<"approve" | "reject" | null>(null);
  const { toast } = useToast();
  const proposal = [...history].reverse().find((h) => h.action === "propose");
  const p = (proposal?.payload ?? {}) as { corrections?: Record<string, { value: unknown; reason: string }>; reason?: string; system_decision_after_corrections?: string };

  function requestAct(action: "approve" | "reject") {
    setErr(null);
    if (reason.trim().length < 3) return setErr("Give a reason (at least 3 characters)");
    setConfirmAction(action);
  }

  async function confirmedAct() {
    if (!confirmAction) return;
    const action = confirmAction;
    setConfirmAction(null);
    setBusy(true);
    try {
      const res = await api.check(r.id, action, reason.trim());
      toast("success", action === "approve"
        ? `Proposal approved — final outcome: ${res.final_outcome ?? "recorded"}`
        : "Proposal sent back to reviewer queue");
      onDone();
    } catch (e) {
      const msg = (e as Error).message;
      setErr(msg);
      toast("error", msg);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Card title="Checker — confirm or send back the reviewer's proposal">
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span>Proposed: <strong>{r.review.proposed_outcome}</strong></span>
            <span className="text-foreground-muted">by <strong>{proposal?.by ?? "reviewer"}</strong></span>
          </div>
          {p.reason && <p className="text-sm text-foreground-muted">Reviewer reason: {p.reason}</p>}
          {p.system_decision_after_corrections && (
            <div className="text-xs text-foreground-muted">
              System decision after corrections: <strong className="text-foreground">{p.system_decision_after_corrections}</strong>
            </div>
          )}

          {p.corrections && Object.keys(p.corrections).length > 0 && (
            <div className="rounded-[var(--radius-md)] border border-border bg-surface-sunken p-3">
              <p className="text-xs font-medium text-foreground-muted mb-1">Corrections made:</p>
              <ul className="space-y-1 text-sm">
                {Object.entries(p.corrections).map(([f, c]) => (
                  <li key={f}>
                    <strong>{FIELD_LABEL[f] ?? f}:</strong> <span className="font-mono">{String(c.value)}</span>
                    <span className="text-foreground-muted ml-1">— {c.reason}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="flex flex-wrap gap-2 items-end border-t border-border pt-3">
            <div className="flex-1 min-w-[200px]">
              <Input label="Checker reason" placeholder="Reason for your decision" value={reason} onChange={(e) => setReason(e.target.value)} />
            </div>
            <Button onClick={() => requestAct("approve")} disabled={busy}>
              <ArrowRight className="h-4 w-4" /> Approve proposal
            </Button>
            <Button variant="danger" onClick={() => requestAct("reject")} disabled={busy}>
              Send back
            </Button>
          </div>
          <ErrorBox error={err} />
        </div>
      </Card>

      <Dialog open={confirmAction !== null} onClose={() => setConfirmAction(null)} title={confirmAction === "approve" ? "Confirm approval" : "Confirm send back"}>
        <div className="space-y-3 text-sm">
          <p className="text-foreground">
            {confirmAction === "approve"
              ? `Confirm final outcome ${r.review.proposed_outcome}?`
              : "Send this cheque back for re-review?"}
          </p>
          <p className="text-foreground-muted">Reason: {reason}</p>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" onClick={() => setConfirmAction(null)}>Cancel</Button>
            <Button variant={confirmAction === "reject" ? "danger" : "primary"} onClick={confirmedAct} disabled={busy}>
              {confirmAction === "approve" ? "Confirm approve" : "Confirm send back"}
            </Button>
          </div>
        </div>
      </Dialog>
    </>
  );
}
