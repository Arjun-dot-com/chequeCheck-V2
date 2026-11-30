import { useEffect, useState } from "react";
import { motion } from "motion/react";
import { ArrowRight, CheckCircle2, ShieldAlert, ShieldCheck, Undo2, UserX } from "lucide-react";
import { api, type ChequeResult, type ProposalPayload, type ReviewEntry } from "../../api";
import { DECISION_LABEL, FIELD_LABEL, dateTime, fieldValue } from "../../format";
import { setNavigationGuard } from "../../lib/router";
import { useToast } from "../../context/ToastContext";
import { Button } from "../common/Button";
import { ConfirmDialog } from "../common/overlays";
import { InlineAlert, SectionLabel, TextArea } from "../common/primitives";
import { DecisionBadge } from "../display/StatusBadge";

/** Original model value vs receiver's corrected value, side by side. */
export function OriginalVsCorrected({ original, corrections }: { original: ChequeResult | null; corrections: ProposalPayload["corrections"] }) {
  const entries = Object.entries(corrections ?? {});
  if (!entries.length) return <p className="text-sm text-fg-muted">The receiver made no field corrections — the proposal is based on the original readings.</p>;
  return (
    <div className="overflow-hidden rounded-[10px] border border-line">
      <table className="dt">
        <thead><tr><th>Field</th><th>Original model reading</th><th>Receiver's correction</th></tr></thead>
        <tbody>
          {entries.map(([f, c]) => {
            const key = f === "cheque_number" ? "micr_line" : f;
            const o = original?.fields[key];
            const orig = f === "cheque_number" ? (o?.value as Record<string, string> | null)?.cheque_number ?? "—" : fieldValue(f, o?.value);
            return (
              <tr key={f}>
                <td className="font-medium text-fg">{FIELD_LABEL[f] ?? f}</td>
                <td><span className="font-mono text-fg-muted">{orig}</span>{o && <span className="ml-1.5 text-xs text-fg-subtle">({o.state}{o.confidence !== null ? `, ${(o.confidence * 100).toFixed(0)}%` : ""})</span>}</td>
                <td><span className="font-mono font-medium text-accent-text">{fieldValue(f, c.value)}</span><p className="text-xs text-fg-muted">{c.reason}</p></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/**
 * Checker workspace — POST /cheques/{id}/check with action approve | reject.
 * In the backend, "reject" returns the proposal to the review queue (it does not reject the cheque);
 * the UI therefore labels it "Return to receiver". Approving a REJECTED proposal finalises the rejection.
 */
export function CheckerApprovalPanel({ r, original, history, me, onDone }: {
  r: ChequeResult; original: ChequeResult | null; history: ReviewEntry[]; me: string; onDone: () => void;
}) {
  const proposalEntry = [...history].reverse().find((h) => h.action === "propose");
  const p = (proposalEntry?.payload ?? {}) as ProposalPayload;
  const maker = proposalEntry?.by ?? null;
  const sameUser = !!maker && maker === me;
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const [action, setAction] = useState<"approve" | "reject" | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<{ action: "approve" | "reject"; final: string | null } | null>(null);
  const { toast } = useToast();
  const proposed = r.review.proposed_outcome ?? p.proposed_outcome ?? "—";

  useEffect(() => {
    setNavigationGuard(reason.trim() && !done ? "You have an unsent checker note. Leave and discard it?" : null);
    return () => setNavigationGuard(null);
  }, [reason, done]);

  const request = (a: "approve" | "reject") => { setTouched(true); setErr(null); if (reason.trim().length >= 3) setAction(a); };

  async function confirm() {
    if (!action) return;
    setBusy(true);
    try {
      const res = await api.check(r.id, action, reason.trim());
      setDone({ action, final: res.final_outcome });
      setNavigationGuard(null);
      toast("success", action === "approve" ? "Proposal approved" : "Returned to receiver",
        action === "approve" ? `Final outcome: ${DECISION_LABEL[res.final_outcome ?? ""] ?? res.final_outcome}` : "The cheque is back in the review queue.");
    } catch (e) {
      setErr((e as Error).message);
      toast("error", "Action not recorded", (e as Error).message);
    } finally { setBusy(false); setAction(null); }
  }

  if (done) {
    return (
      <motion.div initial={{ opacity: 0, scale: 0.98 }} animate={{ opacity: 1, scale: 1 }} className="card p-6 text-center">
        <div className={`mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-full ${done.action === "approve" ? "bg-success-bg text-success" : "bg-warning-bg text-warning"}`}>
          {done.action === "approve" ? <CheckCircle2 className="h-6 w-6" /> : <Undo2 className="h-6 w-6" />}
        </div>
        <h3 className="text-lg font-semibold text-fg">{done.action === "approve" ? "Decision finalised" : "Returned for revision"}</h3>
        <p className="mt-1 text-sm text-fg-muted">
          {done.action === "approve" ? <>The final outcome is <strong className="text-fg">{DECISION_LABEL[done.final ?? ""] ?? done.final}</strong>, recorded under your name with a timestamp.</>
            : "The receiver's proposal was cleared and the cheque re-entered the review queue. The next proposal starts a fresh run."}
        </p>
        <Button className="mt-5" variant="secondary" onClick={onDone}>Continue</Button>
      </motion.div>
    );
  }

  return (
    <div className="space-y-5">
      {sameUser && (
        <InlineAlert tone="danger" title="You made this proposal">
          Maker-checker separation requires a different person. You (<strong>{me}</strong>) proposed this decision, so you cannot check it.
          The server enforces this rule too.
        </InlineAlert>
      )}

      <div className="rounded-[12px] border border-line bg-sunken/50 p-4">
        <SectionLabel className="mb-2">Proposal under examination</SectionLabel>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-fg-muted">Original system decision</span><DecisionBadge outcome={p.system_decision_original ?? original?.decision?.outcome} />
          <ArrowRight className="h-4 w-4 text-fg-subtle" />
          <span className="text-fg-muted">Receiver proposed</span><DecisionBadge outcome={proposed} />
        </div>
        {p.system_decision_after_corrections && (
          <p className="mt-2 text-sm text-fg-muted">System decision re-computed on the corrected values: <DecisionBadge outcome={p.system_decision_after_corrections} /></p>
        )}
        <div className="mt-3 rounded-[9px] border border-line bg-surface p-3 text-sm">
          <p className="text-xs font-medium text-fg-subtle">Receiver's explanation · {maker ?? "unknown"} · {dateTime(proposalEntry?.at)}</p>
          <p className="mt-1 text-fg">{p.reason ?? proposalEntry?.notes ?? "—"}</p>
        </div>
      </div>

      <div>
        <SectionLabel className="mb-2">Corrections: original vs receiver</SectionLabel>
        <OriginalVsCorrected original={original} corrections={p.corrections} />
      </div>

      <div className="space-y-3 rounded-[12px] border border-line p-4">
        <SectionLabel>Your independent decision</SectionLabel>
        <TextArea label="Checker's reason" required value={reason} onChange={(e) => setReason(e.target.value)} disabled={sameUser}
          placeholder="Record what you verified, or why the proposal needs revision." error={touched && reason.trim().length < 3 ? "A reason (3+ characters) is required" : null} />
        {err && <InlineAlert tone="danger" title="Not recorded">{err}</InlineAlert>}
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="secondary" icon={Undo2} onClick={() => request("reject")} disabled={sameUser || busy}>Return to receiver</Button>
          <Button variant={proposed === "REJECTED" ? "danger" : "primary"} icon={sameUser ? UserX : ShieldCheck} onClick={() => request("approve")} disabled={sameUser || busy}>
            Approve proposal ({DECISION_LABEL[proposed] ?? proposed})
          </Button>
        </div>
        <p className="text-xs text-fg-muted">The backend supports two checker actions: approve the proposal (making it final) or return it to the receiver. There is no separate checker-initiated rejection — to reject, the receiver proposes "Rejected" and you approve it.</p>
      </div>

      <ConfirmDialog open={action !== null} onClose={() => setAction(null)} onConfirm={confirm} busy={busy}
        icon={action === "approve" ? ShieldCheck : ShieldAlert}
        title={action === "approve" ? "Approve and finalise?" : "Return to receiver?"}
        confirmLabel={action === "approve" ? `Finalise as ${DECISION_LABEL[proposed] ?? proposed}` : "Return for revision"}
        confirmVariant={action === "approve" && proposed === "REJECTED" ? "danger" : "primary"}
        consequence={action === "approve"
          ? <>This makes <strong>{DECISION_LABEL[proposed] ?? proposed}</strong> the final outcome for this cheque, recorded under <strong>{me}</strong>. Finalised outcomes cannot be undone from this interface.</>
          : <>The proposal will be cleared and the cheque returns to the review queue for a receiver to revise. Your reason is recorded in the review history and audit log.</>}>
        <p className="text-fg-muted"><span className="font-medium text-fg">Your reason: </span>{reason}</p>
      </ConfirmDialog>
    </div>
  );
}
