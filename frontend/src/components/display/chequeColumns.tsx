import type { ChequeSummary } from "../../hooks/useChequeSummaries";
import { DECISION_LABEL, dateTime, rupees, shortId, ruleName, timeAgo } from "../../format";
import { Skeleton } from "../common/primitives";
import type { Column } from "./DataTable";
import { DecisionBadge, ModeBadge, StatusBadge } from "./StatusBadge";

/** Column library for cheque tables; pages pick the columns relevant to their role. */
export const chequeCol = {
  id: {
    key: "id", header: "Cheque ID", sort: (r: ChequeSummary) => r.id,
    render: (r: ChequeSummary) => <span className="font-mono text-[13px] font-semibold text-accent-text">{shortId(r.id)}</span>,
  } as Column<ChequeSummary>,
  submitted: {
    key: "created", header: "Submitted", sort: (r: ChequeSummary) => r.created_at,
    render: (r: ChequeSummary) => <span className="tabular whitespace-nowrap text-fg-muted">{dateTime(r.created_at)}</span>,
  } as Column<ChequeSummary>,
  mode: { key: "mode", header: "Mode", hideBelow: "md", sort: (r: ChequeSummary) => r.mode, render: (r: ChequeSummary) => <ModeBadge mode={r.mode} /> } as Column<ChequeSummary>,
  status: {
    key: "status", header: "Status", sort: (r: ChequeSummary) => r.status,
    render: (r: ChequeSummary) => (r.status === "decided" && !r.enriched ? <Skeleton className="h-5 w-24 rounded-[6px]" /> : <StatusBadge status={r.status} withHelp />),
  } as Column<ChequeSummary>,
  amount: {
    key: "amount", header: "Amount (read)", align: "right", hideBelow: "sm", sort: (r: ChequeSummary) => r.amountPaise,
    render: (r: ChequeSummary) => <span className="tabular font-mono">{r.enriched ? rupees(r.amountPaise) : "…"}</span>,
  } as Column<ChequeSummary>,
  payee: {
    key: "payee", header: "Payee (read)", hideBelow: "lg", sort: (r: ChequeSummary) => r.payee,
    render: (r: ChequeSummary) => <span className="block max-w-[180px] truncate">{r.payee ?? <span className="text-fg-subtle">—</span>}</span>,
  } as Column<ChequeSummary>,
  rule: {
    key: "rule", header: "Deciding rule", hideBelow: "xl", sort: (r: ChequeSummary) => r.decidingRule,
    render: (r: ChequeSummary) => r.decidingRule ? <span className="block max-w-[220px] truncate text-[13px] text-fg-muted" title={ruleName(r.decidingRule)}>{ruleName(r.decidingRule)}</span> : <span className="text-fg-subtle">—</span>,
  } as Column<ChequeSummary>,
  system: {
    key: "system", header: "System decision", hideBelow: "lg", sort: (r: ChequeSummary) => r.systemOutcome,
    render: (r: ChequeSummary) => <DecisionBadge outcome={r.systemOutcome} />,
  } as Column<ChequeSummary>,
  final: {
    key: "final", header: "Final (human)", hideBelow: "md", sort: (r: ChequeSummary) => r.final_outcome,
    render: (r: ChequeSummary) => r.final_outcome ? <span title={`${DECISION_LABEL[r.final_outcome] ?? r.final_outcome} by ${r.finalBy ?? "?"}`}><DecisionBadge outcome={r.final_outcome} /></span> : <span className="text-fg-subtle">—</span>,
  } as Column<ChequeSummary>,
  finalBy: {
    key: "finalBy", header: "Finalised by", hideBelow: "lg", sort: (r: ChequeSummary) => r.finalBy,
    render: (r: ChequeSummary) => r.finalBy ? <span><span className="text-fg">{r.finalBy}</span><span className="block text-xs text-fg-subtle">{dateTime(r.finalAt)}</span></span> : <span className="text-fg-subtle">—</span>,
  } as Column<ChequeSummary>,
  updated: {
    // Submission time, or the human final-outcome time when there is one (the list API exposes no other timestamps).
    key: "updated", header: "Last activity", hideBelow: "lg", sort: (r: ChequeSummary) => r.finalAt ?? r.created_at,
    render: (r: ChequeSummary) => <span className="text-fg-muted">{timeAgo(r.finalAt ?? r.created_at)}</span>,
  } as Column<ChequeSummary>,
};
