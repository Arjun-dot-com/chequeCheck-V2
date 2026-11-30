import { CheckCircle2, ClipboardEdit, Undo2, type LucideIcon } from "lucide-react";
import type { ReviewEntry } from "../../api";
import { DECISION_LABEL, FIELD_LABEL, dateTime, fieldValue } from "../../format";
import { Badge, EmptyState } from "../common/primitives";

const META: Record<string, { label: string; icon: LucideIcon; tone: "accent" | "success" | "warning" }> = {
  propose: { label: "Receiver proposal", icon: ClipboardEdit, tone: "accent" },
  check_approve: { label: "Checker approved", icon: CheckCircle2, tone: "success" },
  check_reject: { label: "Returned to receiver", icon: Undo2, tone: "warning" },
};
const DOT: Record<string, string> = { accent: "bg-accent text-on-accent", success: "bg-success text-white", warning: "bg-warning text-white" };

/** Maker-checker history (GET /cheques/{id}/review-history), oldest first. */
export function ReviewHistory({ items }: { items: ReviewEntry[] }) {
  if (!items.length) return <EmptyState compact icon={ClipboardEdit} title="No human review yet" description="Receiver proposals and checker actions will appear here." />;
  return (
    <ol className="relative space-y-5 pl-9">
      <span className="absolute bottom-2 left-[13px] top-2 w-px bg-line" aria-hidden />
      {items.map((h, i) => {
        const m = META[h.action] ?? { label: h.action, icon: ClipboardEdit, tone: "accent" as const };
        const Icon = m.icon;
        const corrections = (h.payload.corrections ?? {}) as Record<string, { value: unknown; reason: string }>;
        const proposed = (h.payload.proposed_outcome as string | undefined) ?? null;
        return (
          <li key={i} className="relative">
            <span className={`absolute -left-9 top-0 flex h-7 w-7 items-center justify-center rounded-full ring-4 ring-surface ${DOT[m.tone]}`}><Icon className="h-3.5 w-3.5" aria-hidden /></span>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-semibold text-fg">{m.label}</span>
              {proposed && <Badge tone="neutral">{DECISION_LABEL[proposed] ?? proposed}</Badge>}
              <span className="text-xs text-fg-muted">by <strong className="text-fg">{h.by}</strong> · {dateTime(h.at)}</span>
            </div>
            {h.notes && <p className="mt-1 text-sm text-fg-muted">“{h.notes}”</p>}
            {Object.keys(corrections).length > 0 && (
              <ul className="mt-2 space-y-1 rounded-[8px] border border-line-soft bg-sunken/50 p-2.5 text-xs">
                {Object.entries(corrections).map(([f, c]) => (
                  <li key={f}><span className="font-medium text-fg">{FIELD_LABEL[f] ?? f}</span> → <span className="font-mono text-accent-text">{fieldValue(f, c.value)}</span> <span className="text-fg-muted">— {c.reason}</span></li>
                ))}
              </ul>
            )}
          </li>
        );
      })}
    </ol>
  );
}
