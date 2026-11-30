import { useMemo, useState } from "react";
import { Info, Landmark, RefreshCw, Server } from "lucide-react";
import type { Outcome } from "../api";
import { api } from "../api";
import { OUTCOME_LABEL, fieldValue, ruleName, shortId, dateTime } from "../format";
import { useAsync } from "../hooks/useAsync";
import { useChequeSummaries, type ChequeSummary } from "../hooks/useChequeSummaries";
import { navigate } from "../lib/router";
import { PageContainer, PageHeader } from "../components/layout/Page";
import { Badge, Card, InlineAlert, Tooltip } from "../components/common/primitives";
import { Button } from "../components/common/Button";
import { DataTable, FilterChips } from "../components/display/DataTable";
import { StatusBadge, outcomeIcon, outcomeTone } from "../components/display/StatusBadge";

const RULES = ["AC-01", "AC-02", "AC-03", "AC-04", "AC-05", "AC-06", "SG-01", "TM-02"];
const TEXT: Record<string, string> = { success: "text-success", danger: "text-danger", warning: "text-warning", neutral: "text-fg-subtle" };

function Cell({ r, rule }: { r: ChequeSummary; rule: string }) {
  const c = r.checks.find((x) => x.rule_id === rule);
  if (!c) return <span className="text-fg-subtle">—</span>;
  const Icon = outcomeIcon(c.outcome as Outcome);
  return (
    <Tooltip content={<span><strong>{OUTCOME_LABEL[c.outcome as Outcome]}</strong><br />{c.reason}</span>}>
      <span tabIndex={0} className={`inline-flex ${TEXT[outcomeTone(c.outcome as Outcome)]}`} aria-label={`${rule}: ${OUTCOME_LABEL[c.outcome as Outcome]}`}>
        <Icon className="h-[18px] w-[18px]" />
      </span>
    </Tooltip>
  );
}

/**
 * Account checks run against the mock core bank (paying-bank mode). The main API exposes these only as
 * per-cheque check results; it has no endpoints to list or manage accounts, stop payments, Positive Pay
 * registrations or signature references — so this page shows real check outcomes and states that limitation.
 */
export default function AccountsPage() {
  const q = useChequeSummaries({ enrich: 120 });
  const health = useAsync(() => api.health(), []);
  const [only, setOnly] = useState("all");
  const paying = useMemo(() => (q.rows ?? []).filter((r) => r.mode === "paying"), [q.rows]);
  const failing = (r: ChequeSummary) => r.checks.some((c) => RULES.includes(c.rule_id) && (c.outcome === "fail_verified" || c.outcome === "fail_unverified"));
  const rows = q.rows ? paying.filter((r) => only === "all" || (only === "flagged" ? failing(r) : r.checks.some((c) => c.rule_id === only && c.outcome !== "pass" && c.outcome !== "not_applicable"))) : null;
  const bank = health.data?.components.mock_bank;

  return (
    <PageContainer wide>
      <PageHeader eyebrow="Bank administration" title="Account checks"
        description="Outcomes of account, Positive Pay, stop-payment, duplicate and signature checks for paying-bank cheques."
        meta={bank && <Badge tone={bank.ready ? "success" : "warning"} icon={Server}>Mock core bank {bank.ready ? "reachable" : "unavailable"}{bank.detail ? ` · ${bank.detail}` : ""}</Badge>}
        actions={<Button variant="secondary" icon={RefreshCw} onClick={() => { q.reload(); health.reload(); }}>Refresh</Button>} />

      <InlineAlert tone="info" className="mb-5" title="What this console can and cannot do">
        Account records live in the separate mock core bank service (fictional data). The ChequeCheck API does not provide endpoints to list or edit
        accounts, cheque books, stop-payment instructions, Positive Pay registrations or reference signatures, so those management screens are not offered here.
        Account data is seeded by <span className="font-mono">mock_bank/seed.py</span>.
      </InlineAlert>

      <Card bodyClassName="">
        <div className="flex flex-wrap items-center gap-3 border-b border-line-soft p-4">
          <FilterChips label="Filter" value={only} onChange={setOnly} options={[
            { value: "all", label: "All paying-bank", count: paying.length },
            { value: "flagged", label: "Any account flag", count: paying.filter(failing).length },
            { value: "AC-03", label: "Stop payment" }, { value: "AC-05", label: "Positive Pay" }, { value: "AC-06", label: "Duplicate" }, { value: "SG-01", label: "Signature" },
          ]} />
        </div>
        <DataTable caption="Account check outcomes" rows={rows} loading={q.loading} error={q.error} onRetry={q.reload} rowKey={(r) => r.id}
          onRowClick={(r) => navigate(`/cheque/${r.id}`)} pageSize={15}
          columns={[
            { key: "id", header: "Cheque", sort: (r) => r.id, render: (r) => <span className="font-mono text-[13px] font-semibold text-accent-text">{shortId(r.id)}</span> },
            { key: "date", header: "Presented", hideBelow: "lg", sort: (r) => r.created_at, render: (r) => <span className="tabular whitespace-nowrap text-fg-muted">{dateTime(r.created_at)}</span> },
            { key: "acct", header: "Account (masked)", hideBelow: "md", render: (r) => <span className="font-mono text-xs">{r.account ? fieldValue("account_number", r.account) : r.enriched ? "—" : "…"}</span> },
            ...RULES.map((rule) => ({ key: rule, header: <Tooltip content={ruleName(rule)}><span>{rule}</span></Tooltip>, align: "center" as const, render: (r: ChequeSummary) => r.enriched ? <Cell r={r} rule={rule} /> : <span className="text-fg-subtle">…</span> })),
            { key: "status", header: "Status", render: (r) => <StatusBadge status={r.status} /> },
          ]}
          empty={{ icon: Landmark, title: "No paying-bank cheques", description: "Upload a cheque in Paying bank mode to run account checks against the mock core bank." }} />
      </Card>
      <p className="mt-2 flex items-center gap-1.5 text-xs text-fg-subtle"><Info className="h-3.5 w-3.5" />Hover an icon for the check's reason. Dashed / grey icons mean not checked or not applicable — never a pass.</p>
    </PageContainer>
  );
}
