import type { ChequeResult } from "../api";
import { CHECK_GROUPS, DECISION_STYLE, FIELD_LABEL, OUTCOME_STYLE, STATE_STYLE, fieldValue } from "../format";
import { Badge, Card } from "./ui";

export function DecisionBanner({ r }: { r: ChequeResult }) {
  const d = r.decision;
  if (!d) return <div className="rounded-lg bg-slate-200 px-4 py-3 text-sm">Processing… (stage {r.stage})</div>;
  const st = DECISION_STYLE[d.outcome] ?? { title: d.outcome, cls: "bg-slate-700" };
  return (
    <div className={`rounded-lg px-4 py-3 text-white ${st.cls}`}>
      <div className="flex flex-wrap items-baseline gap-3">
        <span className="text-lg font-semibold">{st.title}</span>
        <span className="text-sm opacity-90">system decision · step {d.step} · deciding rule <b>{d.deciding_rule}</b></span>
        {d.release_date && <span className="text-sm">release date {d.release_date}</span>}
        {r.risk && <span className="ml-auto rounded bg-white/20 px-2 py-0.5 text-xs">risk band: {r.risk.band} (uncalibrated)</span>}
      </div>
      <ul className="mt-2 list-disc pl-5 text-sm opacity-95">{d.reasons.slice(0, 6).map((x, i) => <li key={i}>{x}</li>)}</ul>
      {d.return_reasons.length > 0 && <div className="mt-1 text-sm">Return reasons: {d.return_reasons.join("; ")}</div>}
      {r.review.final_outcome && (
        <div className="mt-2 rounded bg-white/15 px-2 py-1 text-sm">
          Human final outcome: <b>{r.review.final_outcome}</b> by {r.review.final_by} at {r.review.final_at}
        </div>
      )}
      {!r.review.final_outcome && r.review.proposed_outcome && (
        <div className="mt-2 rounded bg-white/15 px-2 py-1 text-sm">Reviewer proposed <b>{r.review.proposed_outcome}</b> — awaiting checker</div>
      )}
    </div>
  );
}

export function FieldsTable({ r }: { r: ChequeResult }) {
  return (
    <Card title={`Extracted fields${r.run ? ` (run ${r.run})` : ""}`}>
      <table className="w-full text-sm">
        <thead><tr className="text-left text-xs text-slate-500"><th className="py-1">Field</th><th>Value</th><th>State</th><th>Conf.</th><th>Calibration</th></tr></thead>
        <tbody>
          {Object.entries(r.fields).map(([name, f]) => (
            <tr key={name} className="border-t border-slate-100 align-top">
              <td className="py-1 pr-2 font-medium">{FIELD_LABEL[name] ?? name}</td>
              <td className="pr-2 font-mono text-xs">{fieldValue(name, f.value)}</td>
              <td><Badge cls={STATE_STYLE[f.state].badge}>{STATE_STYLE[f.state].label}</Badge></td>
              <td className="text-xs">{f.confidence === null ? "—" : f.confidence.toFixed(3)}</td>
              <td className="text-xs text-slate-600">{f.calibration}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

export function ChecksList({ r }: { r: ChequeResult }) {
  return (
    <Card title="Checks">
      <div className="space-y-4">
        {CHECK_GROUPS.map((g) => {
          const items = r.checks.filter((c) => g.match(c.rule_id));
          if (!items.length) return null;
          return (
            <div key={g.name}>
              <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">{g.name}</h3>
              <ul className="space-y-1">
                {items.map((c) => (
                  <li key={c.rule_id} className="flex flex-wrap items-start gap-2 text-sm">
                    <span className="w-14 shrink-0 font-mono text-xs">{c.rule_id}</span>
                    <Badge cls={OUTCOME_STYLE[c.outcome].cls}>{OUTCOME_STYLE[c.outcome].label}</Badge>
                    <span className="text-xs text-slate-500">{c.requirement}{c.hard ? " · hard" : ""}</span>
                    <span className="flex-1 text-slate-700">{c.outcome === "not_checked" ? `reason: ${c.reason}` : c.reason}</span>
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>
    </Card>
  );
}
