import { useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { ChevronDown, Info } from "lucide-react";
import type { Check, Outcome } from "../../api";
import { CHECK_GROUPS, OUTCOME_LABEL, explainCheck, ruleName } from "../../format";
import { Badge } from "../common/primitives";
import { CheckOutcomeBadge, outcomeIcon, outcomeTone } from "../display/StatusBadge";

const ORDER: Outcome[] = ["fail_verified", "fail_unverified", "not_checked", "pass", "not_applicable"];
const TEXT: Record<string, string> = { success: "text-success", danger: "text-danger", warning: "text-warning", neutral: "text-neutral" };

function CheckRow({ c, highlight }: { c: Check; highlight?: boolean }) {
  const Icon = outcomeIcon(c.outcome);
  const explain = explainCheck(c.rule_id, c.outcome);
  return (
    <li className={`flex gap-3 rounded-[9px] px-3 py-2.5 ${highlight ? "bg-warning-bg/50" : ""}`}>
      <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${TEXT[outcomeTone(c.outcome)]}`} aria-hidden />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-[13px] font-medium text-fg">{ruleName(c.rule_id)}</span>
          <span className="font-mono text-[11px] text-fg-subtle">{c.rule_id}</span>
        </div>
        {explain && <p className="mt-0.5 text-[13px] text-fg">{explain}</p>}
        <p className="mt-0.5 text-xs text-fg-muted">{c.outcome === "not_checked" ? `Not checked — ${c.reason}` : c.reason}</p>
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
          <CheckOutcomeBadge outcome={c.outcome} />
          <Badge tone="neutral">{c.requirement === "required" ? "Required" : "Optional"}</Badge>
          {c.hard && <Badge tone="danger">Hard rule</Badge>}
        </div>
      </div>
    </li>
  );
}

/** Findings grouped by category. Failures and not-checked open by default; passes are never shown for skipped checks. */
export function ValidationFindings({ checks, compact = false }: { checks: Check[]; compact?: boolean }) {
  const counts = ORDER.map((o) => [o, checks.filter((c) => c.outcome === o).length] as const).filter(([, n]) => n > 0);
  const groups = CHECK_GROUPS.map((g) => ({ ...g, items: checks.filter((c) => g.match(c.rule_id)).sort((a, b) => ORDER.indexOf(a.outcome) - ORDER.indexOf(b.outcome)) }))
    .filter((g) => g.items.length);
  const [open, setOpen] = useState<Set<string>>(() => new Set(groups.filter((g) => g.items.some((c) => c.outcome !== "pass" && c.outcome !== "not_applicable")).map((g) => g.key)));
  const toggle = (k: string) => setOpen((s) => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n; });

  if (!checks.length) return <p className="text-sm text-fg-muted">No checks have been recorded for this run yet.</p>;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1.5" aria-label="Check summary">
        {counts.map(([o, n]) => (
          <Badge key={o} tone={outcomeTone(o)} icon={outcomeIcon(o)} dashed={o === "not_checked"}><span className="tabular">{n}</span> {OUTCOME_LABEL[o].toLowerCase()}</Badge>
        ))}
      </div>
      {checks.some((c) => c.outcome === "not_checked") && !compact && (
        <p className="flex items-start gap-1.5 text-xs text-fg-muted"><Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />"Not checked" means the check could not run — it is not a pass.</p>
      )}
      <div className="space-y-2">
        {groups.map((g) => {
          const isOpen = open.has(g.key);
          const fails = g.items.filter((c) => c.outcome === "fail_verified" || c.outcome === "fail_unverified").length;
          const nc = g.items.filter((c) => c.outcome === "not_checked").length;
          const passed = g.items.filter((c) => c.outcome === "pass").length;
          return (
            <div key={g.key} className="overflow-hidden rounded-[10px] border border-line">
              <button type="button" onClick={() => toggle(g.key)} aria-expanded={isOpen}
                className="flex w-full items-center gap-3 bg-surface px-3.5 py-2.5 text-left transition-colors hover:bg-accent-soft">
                <ChevronDown className={`h-4 w-4 shrink-0 text-fg-subtle transition-transform duration-200 ${isOpen ? "" : "-rotate-90"}`} aria-hidden />
                <span className="flex-1 text-[13px] font-semibold text-fg">{g.name}</span>
                <span className="flex flex-wrap justify-end gap-1">
                  {fails > 0 && <Badge tone="danger">{fails} failed</Badge>}
                  {nc > 0 && <Badge tone="neutral" dashed>{nc} not checked</Badge>}
                  {passed > 0 && <Badge tone="success">{passed} passed</Badge>}
                  {fails + nc + passed === 0 && <Badge tone="neutral">n/a</Badge>}
                </span>
              </button>
              <AnimatePresence initial={false}>
                {isOpen && (
                  <motion.ul initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.18 }}
                    className="space-y-0.5 overflow-hidden border-t border-line-soft bg-sunken/30 p-1.5">
                    {g.items.map((c) => <CheckRow key={c.rule_id} c={c} highlight={c.outcome === "fail_unverified"} />)}
                  </motion.ul>
                )}
              </AnimatePresence>
            </div>
          );
        })}
      </div>
    </div>
  );
}
