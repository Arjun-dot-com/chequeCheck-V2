import {
  Activity, CheckCircle2, ClipboardEdit, Download, Gavel, GitCompare, KeyRound, Layers, Link2, Link2Off, LogIn, MessageSquare, PencilLine,
  Play, ShieldAlert, Undo2, Upload, UserCog, UserPlus, type LucideIcon,
} from "lucide-react";
import { Badge, CopyButton } from "../common/primitives";

export const ACTION_META: Record<string, { label: string; icon: LucideIcon }> = {
  "cheque.received": { label: "Uploaded cheque", icon: Upload },
  "cheque.stage": { label: "Stage advanced", icon: Activity },
  "cheque.decision": { label: "System decision", icon: Gavel },
  "cheque.replay": { label: "Re-run & compare", icon: GitCompare },
  "cheque.replay_requested": { label: "Requested re-run & compare", icon: GitCompare },
  "cheque.final_outcome": { label: "Final decision", icon: CheckCircle2 },
  "cheque.format_selected": { label: "Chose format at upload", icon: Layers },
  "cheque.format_identified": { label: "Format identified", icon: Layers },
  "cheque.format_override": { label: "Changed cheque format", icon: Layers },
  "cheque.base_run_set": { label: "Re-processed after format change", icon: Activity },
  "review.start": { label: "Started review", icon: Play },
  "field.corrected": { label: "Corrected field", icon: PencilLine },
  "review.remark": { label: "Added review remark", icon: MessageSquare },
  "review.propose": { label: "Reviewed (proposal)", icon: ClipboardEdit },
  "review.proposal_blocked": { label: "Proposal blocked", icon: ShieldAlert },
  "review.check_approve": { label: "Checker verification: approved", icon: CheckCircle2 },
  "review.check_reject": { label: "Checker verification: returned", icon: Undo2 },
  "report.exported": { label: "Exported report", icon: Download },
  "user.created": { label: "Created user", icon: UserPlus },
  "user.role_changed": { label: "Changed user role", icon: UserCog },
  "user.status_changed": { label: "Changed user status", icon: UserCog },
  "user.profile_updated": { label: "Updated user profile", icon: UserCog },
  "user.password_reset": { label: "Reset user password", icon: KeyRound },
  "user.password_changed": { label: "Changed own password", icon: KeyRound },
  "user.login": { label: "Signed in", icon: LogIn },
  "user.login_failed": { label: "Failed sign-in", icon: ShieldAlert },
  "user.login_refused": { label: "Sign-in refused", icon: ShieldAlert },
  "user.seeded_shared_account": { label: "Shared role account created", icon: UserPlus },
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
