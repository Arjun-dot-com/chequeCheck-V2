import { ArrowRight, GitCompare, Info } from "lucide-react";
import type { ReplayResponse } from "../../api";
import { FIELD_LABEL, fieldValue, ruleName } from "../../format";
import { Modal } from "../common/overlays";
import { Button } from "../common/Button";
import { InlineAlert, SectionLabel } from "../common/primitives";
import { DecisionBadge } from "../display/StatusBadge";

/** Result of POST /cheques/{id}/replay. States plainly that the re-run used CURRENT models, not the historical ones. */
export function ReplayDialog({ diff, onClose, onInspect }: { diff: ReplayResponse | null; onClose: () => void; onInspect: (run: number) => void }) {
  const fields = Object.entries(diff?.fields_changed ?? {});
  const checks = Object.entries(diff?.checks_changed ?? {});
  const versions = Object.entries(diff?.version_changes ?? {});
  return (
    <Modal open={!!diff} onClose={onClose} size="lg" icon={GitCompare} title={`Re-run & compare — run ${diff?.run ?? ""}`}
      description="Original decision (run 0) compared with a fresh run on the stored image."
      footer={<><Button variant="secondary" onClick={onClose}>Close</Button>{diff && <Button onClick={() => onInspect(diff.run)}>Inspect run {diff.run}</Button>}</>}>
      {diff && (
        <div className="space-y-5 text-sm">
          <InlineAlert tone="warning" title="Current models, not the historical environment">
            {diff.note}. A matching result does not prove the original environment was reproduced.
          </InlineAlert>
          <div className="flex flex-wrap items-center gap-3 rounded-[10px] border border-line bg-sunken p-3.5">
            <span className="font-medium text-fg">Decision</span>
            <span className="text-fg-muted">original</span><DecisionBadge outcome={diff.decision.before} />
            <ArrowRight className="h-4 w-4 text-fg-subtle" />
            <span className="text-fg-muted">re-run</span><DecisionBadge outcome={diff.decision.after} />
            {diff.decision.before === diff.decision.after && <span className="text-xs text-fg-muted">(unchanged)</span>}
          </div>
          <div>
            <SectionLabel className="mb-1.5">Model / rule version changes ({versions.length})</SectionLabel>
            {versions.length ? (
              <ul className="space-y-1 font-mono text-xs">{versions.map(([k, v]) => <li key={k}><span className="text-fg">{k}</span>: <span className="text-fg-muted">{String(v.before)}</span> → <span className="text-accent-text">{String(v.after)}</span></li>)}</ul>
            ) : <p className="flex items-center gap-1.5 text-fg-muted"><Info className="h-3.5 w-3.5" />Same recorded versions as the original run.</p>}
          </div>
          <div>
            <SectionLabel className="mb-1.5">Fields that changed ({fields.length})</SectionLabel>
            {fields.length ? (
              <div className="overflow-hidden rounded-[10px] border border-line">
                <table className="dt"><thead><tr><th>Field</th><th>Original</th><th>Re-run</th></tr></thead>
                  <tbody>{fields.map(([k, v]) => (
                    <tr key={k}><td className="font-medium">{FIELD_LABEL[k] ?? k}</td>
                      <td className="font-mono text-xs">{fieldValue(k, v.before.value)}<span className="block text-fg-subtle">{String(v.before.state ?? "")}</span></td>
                      <td className="font-mono text-xs">{fieldValue(k, v.after.value)}<span className="block text-fg-subtle">{String(v.after.state ?? "")}</span></td></tr>
                  ))}</tbody></table>
              </div>
            ) : <p className="text-fg-muted">No field differences.</p>}
          </div>
          <div>
            <SectionLabel className="mb-1.5">Checks that changed ({checks.length})</SectionLabel>
            {checks.length ? (
              <ul className="space-y-1">{checks.map(([k, v]) => <li key={k}><span className="font-medium text-fg">{ruleName(k)}</span> <span className="font-mono text-xs text-fg-subtle">{k}</span>: <span className="text-fg-muted">{v.before ?? "—"} → {v.after ?? "—"}</span></li>)}</ul>
            ) : <p className="text-fg-muted">No check outcome differences.</p>}
          </div>
        </div>
      )}
    </Modal>
  );
}
