import { motion } from "motion/react";
import { Check, Loader2, WifiOff, X } from "lucide-react";
import { PIPELINE, REVIEW_STAGES, dateTime } from "../../format";
import type { StageEvent, StreamStatus } from "../../hooks/useChequeEvents";
import { Badge } from "../common/primitives";

/**
 * Stage-by-stage progress built ONLY from stage events the backend reported over SSE (run 0).
 * A stage is shown as complete only once its event has arrived; nothing is inferred from timers.
 */
export function ProcessingTimeline({ events, status, currentStage, compact = false }: {
  events: StageEvent[]; status: StreamStatus; currentStage?: string; compact?: boolean;
}) {
  const run0 = events.filter((e) => !e.run);
  const at = (k: string) => run0.find((e) => e.stage === k)?.at;
  const reached = new Set(run0.map((e) => e.stage));
  const failed = reached.has("FAILED") || currentStage === "FAILED";
  // Stages visited during human review (may repeat: a return to receiver re-enters IN_REVIEW).
  const reviewSteps = REVIEW_STAGES.filter((s) => reached.has(s.key));
  const steps = [...PIPELINE, ...reviewSteps];
  const firstPending = steps.findIndex((s) => !reached.has(s.key));
  const live = status === "live" || status === "connecting" || status === "reconnecting";

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <p className="text-[13px] font-semibold text-fg">Processing timeline</p>
        {status === "live" && <Badge tone="info"><span className="live-dot mr-1 h-1.5 w-1.5" aria-hidden />Live</Badge>}
        {status === "reconnecting" && <Badge tone="warning" icon={Loader2} className="[&>svg]:animate-spin">Reconnecting…</Badge>}
        {status === "error" && <Badge tone="warning" icon={WifiOff}>Live updates unavailable</Badge>}
      </div>
      <ol className={`flex ${compact ? "flex-col gap-0" : "flex-col gap-0 md:flex-row md:gap-0"}`} aria-label="Pipeline stages">
        {steps.map((s, i) => {
          const done = reached.has(s.key);
          const isFailHere = failed && i === firstPending;
          const isCurrent = !failed && live && i === firstPending;
          const last = i === steps.length - 1;
          return (
            <li key={s.key} className={`relative flex flex-1 gap-3 ${compact ? "pb-4" : "pb-4 md:flex-col md:items-center md:gap-2 md:pb-0 md:text-center"}`}
              aria-current={isCurrent ? "step" : undefined}>
              {!last && (
                <span aria-hidden className={`absolute bg-line ${compact ? "left-[13px] top-7 h-[calc(100%-22px)] w-0.5" : "left-[13px] top-7 h-[calc(100%-22px)] w-0.5 md:left-[calc(50%+18px)] md:top-[13px] md:h-0.5 md:w-[calc(100%-36px)]"}`}>
                  <motion.span className="absolute inset-0 origin-top bg-accent md:origin-left" initial={false}
                    animate={{ scaleY: done && reached.has(steps[i + 1]?.key) ? 1 : 0, scaleX: 1 }} transition={{ duration: 0.35 }} />
                </span>
              )}
              <span className={`relative z-[1] flex h-7 w-7 shrink-0 items-center justify-center rounded-full border-2 text-xs font-semibold transition-colors duration-300
                ${isFailHere ? "border-danger bg-danger-bg text-danger" : done ? "border-accent bg-accent text-on-accent" : isCurrent ? "border-accent bg-surface text-accent-text" : "border-line bg-surface text-fg-subtle"}`}>
                {isFailHere ? <X className="h-3.5 w-3.5" /> : done ? <Check className="h-3.5 w-3.5" /> : isCurrent ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : i + 1}
              </span>
              <div className="min-w-0 md:px-1">
                <p className={`text-[13px] font-medium ${done || isCurrent ? "text-fg" : "text-fg-muted"}`}>{s.label}</p>
                {!compact && <p className="text-[11px] text-fg-subtle md:hidden lg:block">{s.desc}</p>}
                <p className="tabular text-[11px] text-fg-subtle">{isFailHere ? "Failed" : done ? dateTime(at(s.key)).split(", ").pop() : isCurrent ? "In progress" : "Pending"}</p>
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
