import { ArrowRight, Ban, CheckCircle2, AlertTriangle, PauseCircle, RefreshCcw, Hourglass } from "lucide-react";
import type { ReactNode } from "react";
import type { ChequeSummary } from "../../hooks/useChequeSummaries";
import { countBy } from "../../hooks/useChequeSummaries";
import { navigate } from "../../lib/router";
import { Button } from "../../components/common/Button";
import { StackedBar } from "../../components/display/Distribution";

export function SeeAll({ to, children = "View all" }: { to: string; children?: ReactNode }) {
  return <Button size="sm" variant="ghost" iconRight={ArrowRight} onClick={() => navigate(to)}>{children}</Button>;
}

/** Note shown under metrics so users know exactly what the numbers cover. */
export function ScopeNote({ total, enrich, enriching }: { total: number; enrich: number; enriching: boolean }) {
  return (
    <p className="mt-2 text-xs text-fg-subtle">
      Computed from the {total} most recent cheques returned by the API{total > enrich ? `; decision details resolved for the newest ${enrich}` : ""}.
      {enriching && " Resolving decisions…"}
    </p>
  );
}

export function OutcomeDistribution({ rows }: { rows: ChequeSummary[] }) {
  return (
    <StackedBar label="Cheque status distribution" items={[
      { key: "approved", label: "Approved", value: countBy(rows, (r) => r.status === "approved"), tone: "success", icon: CheckCircle2 },
      { key: "review", label: "Needs review", value: countBy(rows, (r) => r.status === "needs_review" || r.status === "returned"), tone: "warning", icon: AlertTriangle },
      { key: "checker", label: "Awaiting checker", value: countBy(rows, (r) => r.status === "awaiting_checker"), tone: "info", icon: Hourglass },
      { key: "rejected", label: "Rejected", value: countBy(rows, (r) => r.status === "rejected"), tone: "danger", icon: Ban },
      { key: "hold", label: "On hold", value: countBy(rows, (r) => r.status === "on_hold"), tone: "violet", icon: PauseCircle },
      { key: "recapture", label: "Recapture / failed / processing", value: countBy(rows, (r) => ["recapture", "failed", "processing"].includes(r.status)), tone: "neutral", icon: RefreshCcw },
    ]} />
  );
}
