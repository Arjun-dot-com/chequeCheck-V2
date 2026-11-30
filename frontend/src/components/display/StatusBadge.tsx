// Every status is shown with an icon AND text — colour is never the only signal.
import {
  AlertTriangle, Ban, CheckCircle2, CircleDashed, CircleSlash, Clock, Hourglass, Loader2, MinusCircle, PauseCircle,
  RefreshCcw, ShieldAlert, ShieldCheck, ShieldOff, ShieldQuestion, ShieldX, Undo2, XCircle, type LucideIcon,
} from "lucide-react";
import type { FieldState, Outcome } from "../../api";
import { DECISION_LABEL, OUTCOME_HELP, OUTCOME_LABEL, STATE_HELP, STATE_LABEL, STATUS_META, type ChequeStatus, type Tone } from "../../format";
import { Badge, Tooltip } from "../common/primitives";

const STATUS_ICON: Record<ChequeStatus, LucideIcon> = {
  processing: Loader2, failed: XCircle, approved: CheckCircle2, needs_review: AlertTriangle, rejected: Ban,
  on_hold: PauseCircle, recapture: RefreshCcw, awaiting_checker: Hourglass, returned: Undo2, decided: CircleDashed,
};

export function StatusBadge({ status, withHelp = false }: { status: ChequeStatus; withHelp?: boolean }) {
  const m = STATUS_META[status];
  const badge = (
    <Badge tone={m.tone} icon={STATUS_ICON[status]} className={status === "processing" ? "[&>svg]:animate-spin" : ""}>
      {m.label}
    </Badge>
  );
  return withHelp ? <Tooltip content={m.help}>{badge}</Tooltip> : badge;
}

const DECISION_TONE: Record<string, Tone> = { APPROVED: "success", NEEDS_REVIEW: "warning", REJECTED: "danger", ON_HOLD: "violet", RECAPTURE: "neutral" };
const DECISION_ICON: Record<string, LucideIcon> = { APPROVED: CheckCircle2, NEEDS_REVIEW: AlertTriangle, REJECTED: Ban, ON_HOLD: PauseCircle, RECAPTURE: RefreshCcw };
export function DecisionBadge({ outcome }: { outcome: string | null | undefined }) {
  if (!outcome) return <span className="text-fg-subtle">—</span>;
  return <Badge tone={DECISION_TONE[outcome] ?? "neutral"} icon={DECISION_ICON[outcome] ?? Clock}>{DECISION_LABEL[outcome] ?? outcome}</Badge>;
}
export const decisionTone = (o: string | null | undefined): Tone => (o && DECISION_TONE[o]) || "neutral";

const STATE_TONE: Record<FieldState, Tone> = { confident: "success", uncertain: "warning", not_detected: "neutral", unsupported: "violet" };
const STATE_ICON: Record<FieldState, LucideIcon> = { confident: CheckCircle2, uncertain: AlertTriangle, not_detected: CircleSlash, unsupported: MinusCircle };
export const fieldTone = (s: FieldState) => STATE_TONE[s];
export function FieldStateBadge({ state }: { state: FieldState }) {
  return <Tooltip content={STATE_HELP[state]}><Badge tone={STATE_TONE[state]} icon={STATE_ICON[state]}>{STATE_LABEL[state]}</Badge></Tooltip>;
}

const OUTCOME_TONE: Record<Outcome, Tone> = { pass: "success", fail_verified: "danger", fail_unverified: "warning", not_checked: "neutral", not_applicable: "neutral" };
const OUTCOME_ICON: Record<Outcome, LucideIcon> = { pass: ShieldCheck, fail_verified: ShieldX, fail_unverified: ShieldAlert, not_checked: ShieldQuestion, not_applicable: ShieldOff };
export const outcomeTone = (o: Outcome) => OUTCOME_TONE[o];
export const outcomeIcon = (o: Outcome) => OUTCOME_ICON[o];
export function CheckOutcomeBadge({ outcome }: { outcome: Outcome }) {
  return (
    <Tooltip content={OUTCOME_HELP[outcome]}>
      {/* not_checked is visually distinct (dashed) so it can never be mistaken for a pass */}
      <Badge tone={OUTCOME_TONE[outcome]} icon={OUTCOME_ICON[outcome]} dashed={outcome === "not_checked"}>{OUTCOME_LABEL[outcome]}</Badge>
    </Tooltip>
  );
}

export function ModeBadge({ mode }: { mode: string }) {
  return <Badge tone="neutral">{mode === "paying" ? "Paying bank" : mode === "presenting" ? "Presenting bank" : mode}</Badge>;
}
