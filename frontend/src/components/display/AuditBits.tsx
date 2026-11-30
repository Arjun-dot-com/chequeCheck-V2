import { Activity, CheckCircle2, ClipboardEdit, Gavel, GitCompare, Link2, Link2Off, ShieldAlert, Undo2, Upload, type LucideIcon } from "lucide-react";
import { Badge, CopyButton } from "../common/primitives";

export const ACTION_META: Record<string, { label: string; icon: LucideIcon }> = {
  "cheque.received": { label: "Cheque received", icon: Upload },
  "cheque.stage": { label: "Stage advanced", icon: Activity },
  "cheque.decision": { label: "System decision", icon: Gavel },
  "cheque.replay": { label: "Re-run & compare", icon: GitCompare },
  "cheque.final_outcome": { label: "Final outcome", icon: CheckCircle2 },
  "review.propose": { label: "Receiver proposal", icon: ClipboardEdit },
  "review.proposal_blocked": { label: "Proposal blocked", icon: ShieldAlert },
  "review.check_approve": { label: "Checker approved", icon: CheckCircle2 },
  "review.check_reject": { label: "Returned to receiver", icon: Undo2 },
};
export const actionLabel = (a: string) => ACTION_META[a]?.label ?? a;
export const actionIcon = (a: string) => ACTION_META[a]?.icon ?? Activity;

export function HashValue({ value, label }: { value: string; label: string }) {
  return (
    <span className="inline-flex max-w-full items-center gap-1">
      <span className="truncate font-mono text-xs text-fg-muted" title={value}>{value.slice(0, 20)}…{value.slice(-6)}</span>
      <CopyButton value={value} label={`Copy ${label}`} />
    </span>
  );
}

/** Chain status as reported by the server's verify_chain(); events after a break are not trustworthy. */
export function ChainBadge({ ok, detail, firstBad }: { ok: boolean; detail?: string; firstBad?: number | null }) {
  return ok
    ? <Badge tone="success" icon={Link2} title={detail}>Hash chain verified{detail ? ` · ${detail}` : ""}</Badge>
    : <Badge tone="danger" icon={Link2Off} title={detail}>Chain broken{firstBad ? ` at row ${firstBad}` : ""}</Badge>;
}
