import { motion } from "motion/react";
import { AlertTriangle, Ban, CalendarClock, CheckCircle2, Gavel, Hourglass, PauseCircle, RefreshCcw, ShieldAlert, UserCheck, type LucideIcon } from "lucide-react";
import type { ChequeResult } from "../../api";
import { DECISION_HELP, DECISION_LABEL, NOT_VERIFIED_NOTE, cleanReason, dateTime, ruleName } from "../../format";
import { Badge, Spinner, Tooltip } from "../common/primitives";
import { DecisionBadge, decisionTone } from "../display/StatusBadge";

const ICON: Record<string, LucideIcon> = { APPROVED: CheckCircle2, NEEDS_REVIEW: AlertTriangle, REJECTED: Ban, ON_HOLD: PauseCircle, RECAPTURE: RefreshCcw };
const SURFACE: Record<string, string> = {
  success: "border-success-line bg-success-bg", warning: "border-warning-line bg-warning-bg", danger: "border-danger-line bg-danger-bg",
  violet: "border-violet-line bg-violet-bg", neutral: "border-neutral-line bg-neutral-bg",
};
const TEXT: Record<string, string> = { success: "text-success", warning: "text-warning", danger: "text-danger", violet: "text-violet", neutral: "text-neutral" };

/** Low / medium / high, explicitly labelled as uncalibrated. Never a 0–100 score. */
export function RiskBand({ risk }: { risk: ChequeResult["risk"] }) {
  if (!risk) return null;
  const levels = ["low", "medium", "high"] as const;
  const idx = levels.indexOf(risk.band as (typeof levels)[number]);
  const colors = ["bg-success", "bg-warning", "bg-danger"];
  return (
    <div className="rounded-[10px] border border-line bg-surface p-3.5">
      <div className="flex items-center justify-between gap-2">
        <p className="flex items-center gap-1.5 text-[13px] font-semibold text-fg"><ShieldAlert className="h-4 w-4 text-fg-muted" aria-hidden />Uncalibrated risk assessment</p>
        <Tooltip content="A rule-based band (low / medium / high), not a calibrated probability or score.">
          <Badge tone={idx === 2 ? "danger" : idx === 1 ? "warning" : idx === 0 ? "success" : "neutral"}>{risk.band.toUpperCase()}</Badge>
        </Tooltip>
      </div>
      <div className="mt-2.5 flex gap-1" aria-hidden>
        {levels.map((l, i) => (
          <div key={l} className="flex-1">
            <div className={`h-1.5 rounded-full ${i <= idx ? colors[idx] : "bg-sunken"}`} />
            <p className={`mt-1 text-center text-[11px] capitalize ${i === idx ? "font-semibold text-fg" : "text-fg-subtle"}`}>{l}</p>
          </div>
        ))}
      </div>
      {risk.reasons.length > 0 && (
        <ul className="mt-2 space-y-0.5 text-xs text-fg-muted">{risk.reasons.map((r, i) => <li key={i}>• {r}</li>)}</ul>
      )}
    </div>
  );
}

export function DecisionPanel({ r }: { r: ChequeResult }) {
  const d = r.decision;
  if (r.failed) {
    return (
      <div className={`rounded-[14px] border p-5 ${SURFACE.danger}`}>
        <p className="flex items-center gap-2 text-lg font-semibold text-danger"><Ban className="h-5 w-5" />Processing failed</p>
        <p className="mt-1 text-sm text-fg-muted">The pipeline stopped before a decision. Details are recorded in the server logs; the cheque can be uploaded again.</p>
      </div>
    );
  }
  if (!d) {
    return (
      <div className="flex items-center gap-3 rounded-[14px] border border-info-line bg-info-bg p-5">
        <Spinner />
        <div><p className="font-semibold text-fg">Validation in progress</p><p className="text-sm text-fg-muted">Current stage: {r.stage}. Results appear as soon as the decision is recorded.</p></div>
      </div>
    );
  }
  const final = r.review.final_outcome;
  const shown = final ?? d.outcome;
  const tone = decisionTone(shown);
  const Icon = ICON[shown] ?? Gavel;
  const reasons = d.reasons.map(cleanReason);
  return (
    <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.25 }}
      className={`rounded-[14px] border p-5 ${SURFACE[tone]}`}>
      <div className="flex flex-wrap items-start gap-4">
        <span className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-[12px] bg-surface/80 ${TEXT[tone]}`}><Icon className="h-6 w-6" aria-hidden /></span>
        <div className="min-w-0 flex-1">
          <p className="text-xs font-semibold uppercase tracking-[0.08em] text-fg-muted">{final ? "Final outcome (human-confirmed)" : "System decision"}</p>
          <p className={`text-2xl font-semibold tracking-tight ${TEXT[tone]}`}>{DECISION_LABEL[shown] ?? shown}</p>
          <p className="mt-0.5 text-sm text-fg-muted">{DECISION_HELP[shown]}</p>
        </div>
      </div>

      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <div className="rounded-[10px] bg-surface/70 p-3 text-sm">
          <p className="text-xs font-medium text-fg-subtle">Deciding rule</p>
          <p className="mt-0.5 font-medium text-fg">{ruleName(d.deciding_rule)}</p>
          <p className="font-mono text-[11px] text-fg-subtle">{d.deciding_rule} · precedence step {d.step}</p>
        </div>
        {final ? (
          <div className="rounded-[10px] bg-surface/70 p-3 text-sm">
            <p className="text-xs font-medium text-fg-subtle">Original system decision</p>
            <div className="mt-1"><DecisionBadge outcome={d.outcome} /></div>
            <p className="mt-1 flex items-center gap-1 text-xs text-fg-muted"><UserCheck className="h-3.5 w-3.5" />Finalised by {r.review.final_by} · {dateTime(r.review.final_at)}</p>
          </div>
        ) : r.review.proposed_outcome ? (
          <div className="rounded-[10px] bg-surface/70 p-3 text-sm">
            <p className="text-xs font-medium text-fg-subtle">Receiver's proposal</p>
            <div className="mt-1"><DecisionBadge outcome={r.review.proposed_outcome} /></div>
            <p className="mt-1 flex items-center gap-1 text-xs text-fg-muted"><Hourglass className="h-3.5 w-3.5" />{r.review.checker_required ? "Awaiting checker confirmation" : "Recorded"}</p>
          </div>
        ) : d.release_date ? (
          <div className="rounded-[10px] bg-surface/70 p-3 text-sm">
            <p className="text-xs font-medium text-fg-subtle">Release date</p>
            <p className="mt-0.5 flex items-center gap-1.5 font-medium text-fg"><CalendarClock className="h-4 w-4" />{d.release_date}</p>
          </div>
        ) : null}
      </div>

      {reasons.length > 0 && (
        <div className="mt-4">
          <p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-fg-muted">Reasons</p>
          <ul className="space-y-1.5">
            {reasons.slice(0, 8).map((x, i) => (
              <li key={i} className="flex gap-2 text-sm text-fg">
                <span className={`mt-2 h-1.5 w-1.5 shrink-0 rounded-full ${TEXT[tone].replace("text-", "bg-")}`} aria-hidden />
                <span>{x.rule && <span className="mr-1.5 font-mono text-[11px] text-fg-subtle">{x.rule}</span>}{x.text}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {d.return_reasons.length > 0 && <p className="mt-3 text-sm"><span className="font-semibold text-fg">Return reasons: </span><span className="text-fg-muted">{d.return_reasons.join("; ")}</span></p>}
      <p className="mt-4 border-t border-line/60 pt-3 text-xs text-fg-muted">{NOT_VERIFIED_NOTE} No issue detected does not mean the cheque is authentic.</p>
    </motion.div>
  );
}
