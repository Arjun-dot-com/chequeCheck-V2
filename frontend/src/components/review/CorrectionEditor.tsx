import { useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { ArrowRight, CheckCircle2, ClipboardCheck, PencilLine, RotateCcw, Send, ShieldCheck } from "lucide-react";
import { api, type ChequeResult, type ReviewSubmitResponse } from "../../api";
import { CORRECTABLE, DECISION_LABEL, FIELD_LABEL, fieldValue, rupeesToPaise, rupees } from "../../format";
import { setNavigationGuard } from "../../lib/router";
import { useToast } from "../../context/ToastContext";
import { Button } from "../common/Button";
import { ConfirmDialog } from "../common/overlays";
import { Badge, InlineAlert, SectionLabel, Segmented, TextArea, openDatePicker } from "../common/primitives";
import { FieldStateBadge, DecisionBadge } from "../display/StatusBadge";

type Row = { value: string; reason: string };
const PROPOSALS = ["APPROVED", "REJECTED", "ON_HOLD"] as const;
type Proposal = (typeof PROPOSALS)[number];

function currentValue(r: ChequeResult, field: string): string {
  if (field === "cheque_number") {
    const m = r.fields.micr_line?.value as Record<string, string> | null | undefined;
    return m?.cheque_number ?? "—";
  }
  return fieldValue(field, r.fields[field]?.value);
}
function fieldState(r: ChequeResult, field: string) {
  return r.fields[field === "cheque_number" ? "micr_line" : field]?.state;
}
const PLACEHOLDER: Record<string, string> = {
  amount_words: "Rupees, e.g. 1,25,000", amount_figures: "Rupees, e.g. 1,25,000", date: "YYYY-MM-DD",
  account_number: "9–18 digits", ifsc: "e.g. SBIN0001234", cheque_number: "6 digits", payee: "Payee name",
};
function validateValue(field: string, v: string): string | null {
  const t = v.trim();
  if (!t) return null;
  if (field.startsWith("amount")) return rupeesToPaise(t) ? null : "Enter rupees like 125000 or 1,25,000.50";
  if (field === "date") return /^\d{4}-\d{2}-\d{2}$/.test(t) && !Number.isNaN(Date.parse(t)) ? null : "Use YYYY-MM-DD";
  if (field === "account_number") return /^\d{9,18}$/.test(t) ? null : "9–18 digits";
  if (field === "ifsc") return /^[A-Z]{4}0[A-Z0-9]{6}$/i.test(t) ? null : "Format: 4 letters, 0, 6 letters/digits";
  if (field === "cheque_number") return /^\d{6}$/.test(t) ? null : "Exactly 6 digits";
  return null;
}

/**
 * Receiver (maker) workspace: correct readings with a reason each, then propose an outcome.
 * Uses POST /cheques/{id}/review. Corrections create a new run; the original extraction is never overwritten.
 */
export function CorrectionEditor({ r, onDone }: { r: ChequeResult; onDone: (res: ReviewSubmitResponse) => void }) {
  const [rows, setRows] = useState<Record<string, Row>>({});
  const [editing, setEditing] = useState<Set<string>>(() => new Set(CORRECTABLE.filter((f) => { const s = fieldState(r, f); return s && s !== "confident"; })));
  const [proposal, setProposal] = useState<Proposal>("APPROVED");
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const [done, setDone] = useState<ReviewSubmitResponse | null>(null);
  const { toast } = useToast();

  const changed = useMemo(() => Object.entries(rows).filter(([, x]) => x.value.trim()), [rows]);
  const dirty = changed.length > 0 || reason.trim().length > 0;
  useEffect(() => {
    setNavigationGuard(dirty && !done ? "You have unsaved review changes. Leave this page and discard them?" : null);
    return () => setNavigationGuard(null);
  }, [dirty, done]);

  const errors: Record<string, string> = {};
  for (const [f, x] of changed) {
    const ve = validateValue(f, x.value);
    if (ve) errors[`${f}.value`] = ve;
    if (x.reason.trim().length < 3) errors[`${f}.reason`] = "A reason (3+ characters) is required for every correction";
  }
  if (reason.trim().length < 3) errors.reason = "Explain your proposal (at least 3 characters)";
  const valid = Object.keys(errors).length === 0;

  const set = (f: string, k: keyof Row, v: string) => setRows((o) => ({ ...o, [f]: { ...(o[f] ?? { value: "", reason: "" }), [k]: v } }));
  const clear = (f: string) => { setRows((o) => { const n = { ...o }; delete n[f]; return n; }); setEditing((s) => { const n = new Set(s); n.delete(f); return n; }); };

  async function submit() {
    setBusy(true); setServerError(null);
    try {
      const corrections = changed.map(([field, x]) => ({
        field, value: field.startsWith("amount") ? rupeesToPaise(x.value.trim())! : x.value.trim(), reason: x.reason.trim(),
      }));
      const res = await api.submitReview(r.id, { corrections, proposed_outcome: proposal, reason: reason.trim() });
      setConfirm(false);
      setDone(res);
      setNavigationGuard(null);
      toast("success", res.checker_required ? "Proposal sent to checker" : "Final outcome recorded",
        res.checker_required ? `Awaiting independent confirmation. System decision after corrections: ${DECISION_LABEL[res.system_decision_after_corrections] ?? res.system_decision_after_corrections}.`
          : `Outcome: ${DECISION_LABEL[res.final_outcome ?? ""] ?? res.final_outcome}`);
    } catch (e) {
      setConfirm(false);
      // Inputs are preserved so the receiver can adjust and resubmit.
      setServerError((e as Error).message);
      toast("error", "Review not submitted", (e as Error).message);
    } finally { setBusy(false); }
  }

  if (done) {
    return (
      <motion.div initial={{ opacity: 0, scale: 0.98 }} animate={{ opacity: 1, scale: 1 }} className="card p-6 text-center">
        <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-success-bg text-success"><CheckCircle2 className="h-6 w-6" /></div>
        <h3 className="text-lg font-semibold text-fg">{done.checker_required ? "Proposal submitted for checking" : "Review complete"}</h3>
        <p className="mx-auto mt-1 max-w-md text-sm text-fg-muted">
          {done.checker_required
            ? "Maker-checker applies to this cheque. A different user with the checker role must confirm or return your proposal."
            : "Your proposal did not require a second person, so it is now the final outcome."}
        </p>
        <div className="mt-4 flex flex-wrap items-center justify-center gap-2 text-sm">
          <span className="text-fg-muted">Proposed</span><DecisionBadge outcome={proposal} />
          <ArrowRight className="h-4 w-4 text-fg-subtle" />
          <span className="text-fg-muted">System after corrections</span><DecisionBadge outcome={done.system_decision_after_corrections} />
          {done.final_outcome && <><ArrowRight className="h-4 w-4 text-fg-subtle" /><span className="text-fg-muted">Final</span><DecisionBadge outcome={done.final_outcome} /></>}
        </div>
        <Button className="mt-5" variant="secondary" icon={ClipboardCheck} onClick={() => onDone(done)}>Continue</Button>
      </motion.div>
    );
  }

  return (
    <form onSubmit={(e) => { e.preventDefault(); setTouched(true); if (valid) setConfirm(true); }} className="space-y-5" noValidate>
      <InlineAlert tone="info" title="How corrections work">
        Enter a value only where the reading is wrong; leave other fields untouched. Each correction needs a reason. Corrections create a new
        run — the original model extraction is preserved for audit. Amounts are entered in rupees and stored as integer paise.
      </InlineAlert>

      <div>
        <div className="mb-2 flex items-center justify-between">
          <SectionLabel>Field corrections</SectionLabel>
          {changed.length > 0 && <Badge tone="accent" icon={PencilLine}>{changed.length} modified</Badge>}
        </div>
        <ul className="divide-y divide-line-soft overflow-hidden rounded-[10px] border border-line">
          {CORRECTABLE.map((f) => {
            const st = fieldState(r, f);
            const isEditing = editing.has(f);
            const row = rows[f];
            const isChanged = !!row?.value.trim();
            const preview = f.startsWith("amount") && row?.value && rupeesToPaise(row.value) ? rupees(Number(rupeesToPaise(row.value))) : null;
            return (
              <li key={f} className={`px-3.5 py-3 transition-colors ${isChanged ? "bg-accent-soft" : "bg-surface"}`}>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="w-36 shrink-0 text-[13px] font-medium text-fg">{FIELD_LABEL[f]}</span>
                  {st ? <FieldStateBadge state={st} /> : <Badge tone="neutral">Not read</Badge>}
                  <span className={`min-w-0 flex-1 truncate font-mono text-[13px] max-sm:order-last max-sm:basis-full max-sm:whitespace-normal max-sm:break-words ${isChanged ? "text-fg-subtle line-through" : "text-fg"}`}>{currentValue(r, f)}</span>
                  {!isEditing ? (
                    <Button size="sm" variant="ghost" icon={PencilLine} onClick={() => setEditing((s) => new Set(s).add(f))}>Correct</Button>
                  ) : (
                    <Button size="sm" variant="ghost" icon={RotateCcw} onClick={() => clear(f)}>{isChanged ? "Undo" : "Cancel"}</Button>
                  )}
                </div>
                <AnimatePresence initial={false}>
                  {isEditing && (
                    <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.18 }} className="overflow-hidden">
                      <div className="grid gap-2 pt-2.5 sm:grid-cols-2">
                        <div>
                          {f === "date" ? (
                            // Calendar picker; its value is already "YYYY-MM-DD", the format the review API expects.
                            <input type="date" aria-label={`Corrected ${FIELD_LABEL[f]}`} className="input font-mono" value={row?.value ?? ""}
                              aria-invalid={touched && errors[`${f}.value`] ? true : undefined} onChange={(e) => set(f, "value", e.target.value)}
                              onClick={(e) => openDatePicker(e.currentTarget)} />
                          ) : (
                            <input aria-label={`Corrected ${FIELD_LABEL[f]}`} className="input font-mono" placeholder={PLACEHOLDER[f]} value={row?.value ?? ""}
                              aria-invalid={touched && errors[`${f}.value`] ? true : undefined} onChange={(e) => set(f, "value", e.target.value)} />
                          )}
                          {(touched || row?.value) && errors[`${f}.value`] ? <p className="mt-1 text-xs text-danger">{errors[`${f}.value`]}</p>
                            : preview ? <p className="mt-1 text-xs text-fg-muted">= {preview}</p> : null}
                        </div>
                        <div>
                          <input aria-label={`Reason for correcting ${FIELD_LABEL[f]}`} className="input" placeholder="Reason for this correction" value={row?.reason ?? ""}
                            aria-invalid={touched && errors[`${f}.reason`] ? true : undefined} onChange={(e) => set(f, "reason", e.target.value)} />
                          {touched && errors[`${f}.reason`] && <p className="mt-1 text-xs text-danger">{errors[`${f}.reason`]}</p>}
                        </div>
                      </div>
                    </motion.div>
                  )}
                </AnimatePresence>
              </li>
            );
          })}
        </ul>
      </div>

      <div className="space-y-3 rounded-[12px] border border-line bg-sunken/50 p-4">
        <SectionLabel>Proposed decision</SectionLabel>
        <Segmented label="Proposed decision" value={proposal} onChange={setProposal}
          options={PROPOSALS.map((p) => ({ value: p, label: DECISION_LABEL[p] }))} />
        <p className="text-xs text-fg-muted">
          {proposal === "REJECTED" ? "A proposed rejection always goes to a checker (a different user) before it is final."
            : "Proposals for high-value cheques, unknown amounts, or cases where the system still rejects after corrections go to a checker."}
          {" "}If, after your corrections, a hard rule still fails or the cheque is verified post-dated, the backend only accepts that same outcome.
        </p>
        <TextArea label="Reason for your proposal" required value={reason} onChange={(e) => setReason(e.target.value)}
          placeholder="e.g. Amount in words confirmed against figures; payee legible on zoom." error={touched ? errors.reason : null} />
      </div>

      {serverError && <InlineAlert tone="danger" title="The backend did not accept this review">{serverError}</InlineAlert>}

      <div className="flex flex-wrap items-center justify-end gap-2">
        <Button type="submit" icon={Send} disabled={busy}>Review & submit proposal</Button>
      </div>

      <ConfirmDialog open={confirm} onClose={() => setConfirm(false)} onConfirm={submit} busy={busy} icon={ShieldCheck}
        title="Submit review proposal?" confirmLabel="Confirm & submit"
        confirmVariant={proposal === "REJECTED" ? "danger" : "primary"}
        consequence={<>You are proposing <strong>{DECISION_LABEL[proposal]}</strong> for cheque <span className="font-mono">{r.id.slice(0, 8).toUpperCase()}</span>
          {changed.length ? <> with <strong>{changed.length}</strong> field correction{changed.length > 1 ? "s" : ""}</> : " with no field corrections"}.
          {proposal === "REJECTED" ? " A checker must confirm it." : " It may need a checker depending on amount and rules."}</>}>
        {changed.length > 0 && (
          <ul className="space-y-1.5">
            {changed.map(([f, x]) => (
              <li key={f} className="rounded-[8px] border border-line px-3 py-2">
                <p className="text-[13px] font-medium text-fg">{FIELD_LABEL[f]}</p>
                <p className="font-mono text-xs"><span className="text-fg-subtle line-through">{currentValue(r, f)}</span> <ArrowRight className="inline h-3 w-3" /> <span className="text-fg">{x.value}</span></p>
                <p className="text-xs text-fg-muted">{x.reason}</p>
              </li>
            ))}
          </ul>
        )}
        <p className="text-fg-muted"><span className="font-medium text-fg">Reason: </span>{reason}</p>
      </ConfirmDialog>
    </form>
  );
}
