import { useMemo, useState } from "react";
import { Ban, CheckCheck, RefreshCw, ShieldCheck, UserX } from "lucide-react";
import { api, type Session } from "../api";
import { DECISION_LABEL, dateTime, rupees, shortId } from "../format";
import { useAsync, useDebounced } from "../hooks/useAsync";
import { navigate, useRoute } from "../lib/router";
import { PageContainer, PageHeader } from "../components/layout/Page";
import { Badge, Card, InlineAlert } from "../components/common/primitives";
import { Button } from "../components/common/Button";
import { DataTable, FilterChips, SearchInput } from "../components/display/DataTable";
import { DecisionBadge, ModeBadge } from "../components/display/StatusBadge";

/** High-value highlight uses the backend's own default checker threshold (₹1,00,000 — core/review.py). */
const HIGH_VALUE_PAISE = 1_00_000 * 100;

export default function CheckerQueuePage({ s }: { s: Session }) {
  const route = useRoute();
  const q = useAsync(() => api.checkerQueue(), []);
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const term = useDebounced(search.trim().toLowerCase());
  const items = q.data ?? [];
  const outcomes = useMemo(() => [...new Set(items.map((i) => i.proposed_outcome))], [items]);
  const rows = q.data ? items
    .filter((i) => filter === "all" || (filter === "mine" ? i.proposed_by === s.username : i.proposed_outcome === filter))
    .filter((i) => !term || i.id.toLowerCase().includes(term) || shortId(i.id).toLowerCase().includes(term) || (i.proposal.reason ?? "").toLowerCase().includes(term) || (i.proposed_by ?? "").toLowerCase().includes(term))
    : null;
  const mine = items.filter((i) => i.proposed_by === s.username).length;

  return (
    <PageContainer wide>
      <PageHeader eyebrow="Checker workspace" title="Pending approvals"
        description="Receiver proposals that need an independent second person. Open one to examine the evidence before acting."
        actions={<Button variant="secondary" icon={RefreshCw} onClick={q.reload} loading={q.loading && !!q.data}>Refresh</Button>} />
      {mine > 0 && <InlineAlert tone="warning" className="mb-5" title="Maker-checker separation">{mine} item(s) were proposed by you ({s.username}). You cannot approve your own proposal; they are marked below.</InlineAlert>}
      <Card bodyClassName="">
        <div className="flex flex-col gap-3 border-b border-line-soft p-4 lg:flex-row lg:items-center">
          <FilterChips label="Proposal type" value={filter} onChange={setFilter}
            options={[{ value: "all", label: "All", count: items.length },
              ...outcomes.map((o) => ({ value: o, label: `Proposed ${DECISION_LABEL[o]?.toLowerCase() ?? o}`, count: items.filter((i) => i.proposed_outcome === o).length })),
              ...(mine ? [{ value: "mine", label: "My proposals", count: mine }] : [])]} />
          <div className="flex flex-1 lg:justify-end"><SearchInput value={search} onChange={setSearch} placeholder="ID, receiver or reason…" label="Search checker queue" /></div>
        </div>
        <DataTable caption="Checker queue" rows={rows} loading={q.loading} error={q.error} onRetry={q.reload} rowKey={(r) => r.id}
          selectedKey={route.query.get("id")} onRowClick={(r) => navigate(`/cheque/${r.id}`)} pageSize={15} initialSort={{ key: "date", dir: "asc" }}
          columns={[
            { key: "id", header: "Cheque", sort: (r) => r.id, render: (r) => <span className="font-mono text-[13px] font-semibold text-accent-text">{shortId(r.id)}</span> },
            { key: "p", header: "Proposed decision", sort: (r) => r.proposed_outcome, render: (r) => (
              <div className="flex items-center gap-1.5"><DecisionBadge outcome={r.proposed_outcome} />{r.proposed_outcome === "REJECTED" && <Ban className="h-4 w-4 text-danger" aria-label="Rejection proposal" />}</div>
            ) },
            { key: "amt", header: "Amount", align: "right", sort: (r) => r.amount_paise, render: (r) => (
              <span className={`tabular font-mono ${r.amount_paise !== null && r.amount_paise >= HIGH_VALUE_PAISE ? "font-semibold text-warning" : ""}`}>
                {rupees(r.amount_paise)}{r.amount_paise === null && <span className="block text-[11px] font-sans text-fg-subtle">unknown → checker required</span>}
              </span>
            ) },
            { key: "payee", header: "Payee (corrected)", hideBelow: "xl", render: (r) => {
              const v = r.proposal.corrections?.payee?.value;
              return v ? <span>{String(v)}</span> : <span className="text-fg-subtle">not corrected</span>;
            } },
            { key: "by", header: "Receiver", sort: (r) => r.proposed_by, render: (r) => r.proposed_by === s.username ? <Badge tone="danger" icon={UserX}>You — cannot check</Badge> : <span>{r.proposed_by ?? "—"}</span> },
            { key: "sep", header: "Separation", hideBelow: "md", render: (r) => r.proposed_by === s.username
              ? <Badge tone="danger">Not satisfied</Badge> : <Badge tone="success" icon={ShieldCheck}>Satisfied</Badge> },
            { key: "why", header: "Receiver's reason", hideBelow: "lg", render: (r) => <span className="block max-w-[300px] truncate text-fg-muted" title={r.proposal.reason}>{r.proposal.reason ?? "—"}</span> },
            { key: "mode", header: "Mode", hideBelow: "xl", render: (r) => <ModeBadge mode={r.mode} /> },
            { key: "date", header: "Submitted", hideBelow: "md", sort: (r) => r.created_at, render: (r) => <span className="tabular whitespace-nowrap text-fg-muted">{dateTime(r.created_at)}</span> },
          ]}
          empty={{ icon: CheckCheck, title: "No proposals awaiting confirmation", description: "When a receiver submits a proposal that needs a second person, it will appear here." }} />
      </Card>
      <p className="mt-2 text-xs text-fg-subtle">Amounts at or above ₹1,00,000 (the server's default checker threshold) are highlighted. The checker queue response does not include the review timestamp; it is shown on each cheque's review history.</p>
    </PageContainer>
  );
}
