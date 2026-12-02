import { CheckCircle2, ClipboardEdit, Cpu, Download, Gavel, GitCompare, Layers, MessageSquare, PencilLine, Play, Undo2, Upload, type LucideIcon } from "lucide-react";
import type { Lifecycle, LifecycleStage } from "../../api";
import { DECISION_LABEL, FIELD_LABEL, dateTime, fieldValue } from "../../format";
import { Badge, EmptyState, InlineAlert, Skeleton } from "../common/primitives";
import { Person } from "../display/Person";

const ICON: Record<string, LucideIcon> = {
  "Uploaded": Upload, "Format chosen at upload": Layers, "Format changed": Layers, "Processing": Cpu, "System decision": Gavel,
  "Review started": Play, "Field corrected": PencilLine, "Remark added": MessageSquare, "Reviewed": ClipboardEdit,
  "Checked": CheckCircle2, "Returned by checker": Undo2, "Final decision": CheckCircle2, "Report exported": Download, "Re-run requested": GitCompare,
};

function detail(st: LifecycleStage): string | null {
  const s = st as Record<string, unknown>;
  switch (true) {
    case st.stage === "Field corrected": {
      const b = (s.before as { value?: unknown } | null)?.value, a = (s.after as { value?: unknown } | null)?.value;
      const f = String(s.field ?? "");
      return `${FIELD_LABEL[f] ?? f}: ${fieldValue(f, b)} → ${fieldValue(f, a)}${s.reason ? ` — ${s.reason}` : ""}`;
    }
    case st.stage.startsWith("System decision"): return `${DECISION_LABEL[String(s.outcome)] ?? s.outcome} (${s.deciding_rule})`;
    case st.stage === "Reviewed": return `Proposed ${DECISION_LABEL[String(s.proposed_outcome)] ?? s.proposed_outcome}${s.reason ? ` — ${s.reason}` : ""}`;
    case st.stage === "Final decision": return DECISION_LABEL[String(s.outcome)] ?? String(s.outcome);
    case st.stage === "Remark added": return String(s.text ?? "");
    case st.stage === "Checked" || st.stage === "Returned by checker": return s.reason ? String(s.reason) : null;
    case st.stage === "Format changed": return `${(s.before as { format?: string } | null)?.format ?? "—"} → ${(s.after as { format?: string } | null)?.format ?? "—"}${s.reason ? ` — ${s.reason}` : ""}`;
    case st.stage === "Format chosen at upload": return String(s.format ?? "");
    case st.stage === "Uploaded": return `${s.mode} mode`;
    default: return null;
  }
}

/** Phase 8: the stages this cheque actually went through, each with the responsible person (as recorded then) and time. */
export function ChequeLifecycle({ data, loading, error }: { data: Lifecycle | null; loading: boolean; error: string | null }) {
  if (loading && !data) return <Skeleton className="h-40" />;
  if (error) return <InlineAlert tone="danger">{error}</InlineAlert>;
  if (!data || !data.stages.length) return <EmptyState compact title="No recorded stages" description="Nothing has been recorded for this cheque yet." />;
  return (
    <div>
      {data.note && <InlineAlert tone="info" className="mb-3">{data.note}</InlineAlert>}
      <ol className="relative space-y-0">
        {data.stages.map((st, i) => {
          const Icon = ICON[st.stage.replace(/ \(run \d+\)$/, "")] ?? Gavel;
          const d = detail(st);
          return (
            <li key={`${st.audit_row}-${i}`} className="relative flex gap-3 pb-4 last:pb-0">
              {i < data.stages.length - 1 && <span className="absolute left-[15px] top-8 h-[calc(100%-1.75rem)] w-px bg-line" aria-hidden />}
              <span className="z-[1] flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-line bg-surface"><Icon className="h-4 w-4 text-fg-muted" /></span>
              <div className="min-w-0 flex-1 pt-0.5">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="text-sm font-semibold text-fg">{st.stage}</span>
                  <span className="tabular text-xs text-fg-subtle">{dateTime(st.at)}</span>
                  {st.stage === "Final decision" && <Badge tone="accent">final</Badge>}
                </div>
                <div className="mt-1 text-sm"><Person a={st.actor} /></div>
                {d && <p className="mt-1 break-words text-xs text-fg-muted">{d}</p>}
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
