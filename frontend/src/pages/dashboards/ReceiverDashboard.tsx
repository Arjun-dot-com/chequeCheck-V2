import { ClipboardCheck, ClipboardList, Hourglass, Inbox, Undo2, UserCheck } from "lucide-react";
import { api, type Session } from "../../api";
import { REVIEW_CATEGORY_LABEL, ROLE_BLURB, isToday, reviewCategories, rupees, ruleName, shortId, timeAgo, type ReviewCategory } from "../../format";
import { useAsync } from "../../hooks/useAsync";
import { countBy, useChequeSummaries } from "../../hooks/useChequeSummaries";
import { navigate } from "../../lib/router";
import { PageContainer, PageHeader, greeting } from "../../components/layout/Page";
import { Badge, Card } from "../../components/common/primitives";
import { Button } from "../../components/common/Button";
import { StatCard } from "../../components/display/StatCard";
import { DataTable } from "../../components/display/DataTable";
import { BarList } from "../../components/display/Distribution";
import { ModeBadge } from "../../components/display/StatusBadge";
import { ScopeNote, SeeAll } from "./shared";

export default function ReceiverDashboard({ s }: { s: Session }) {
  const queue = useAsync(() => api.reviewQueue(), []);
  const q = useChequeSummaries({ enrich: 40 });
  const rows = q.rows ?? [];
  const items = queue.data ?? [];
  const cats = new Map<ReviewCategory, number>();
  for (const it of items) for (const c of reviewCategories(it.deciding_rule, it.reasons)) cats.set(c, (cats.get(c) ?? 0) + 1);

  return (
    <PageContainer>
      <PageHeader eyebrow="Receiver workspace" title={`${greeting()}, ${s.username}`} description={ROLE_BLURB.reviewer}
        actions={<Button icon={ClipboardCheck} onClick={() => navigate("/review")}>Open review queue</Button>} />

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
        <StatCard index={0} label="Awaiting review" value={items.length} icon={ClipboardList} tone="warning" loading={queue.loading} to="/review" />
        <StatCard index={1} label="Returned for revision" value={items.filter((i) => i.stage === "IN_REVIEW").length} icon={Undo2} tone="warning" loading={queue.loading} to="/cheques?view=returned" hint="Sent back by a checker" />
        <StatCard index={2} label="Incoming today" value={countBy(rows, (r) => isToday(r.created_at))} icon={Inbox} tone="info" loading={q.loading} to="/cheques" />
        <StatCard index={3} label="Awaiting checker" value={countBy(rows, (r) => r.status === "awaiting_checker")} icon={Hourglass} tone="info" loading={q.loading} to="/cheques?view=awaiting" />
        <StatCard index={4} label="Human-finalised" value={countBy(rows, (r) => !!r.final_outcome)} icon={UserCheck} tone="success" loading={q.loading} to="/cheques?view=final" />
      </div>
      {q.rows && <ScopeNote total={rows.length} enrich={q.enrich} enriching={q.enriching} />}

      <div className="mt-6 grid gap-6 xl:grid-cols-[minmax(0,1fr)_340px]">
        <Card title="Review queue" subtitle="Oldest first — cheques the system could not decide safely" icon={ClipboardList} actions={<SeeAll to="/review">Open workspace</SeeAll>} bodyClassName="">
          <DataTable caption="Review queue preview" rows={queue.data ? items.slice(0, 8) : null} loading={queue.loading} error={queue.error} onRetry={queue.reload}
            rowKey={(r) => r.id} onRowClick={(r) => navigate(`/review?id=${r.id}`)} pageSize={8}
            columns={[
              { key: "id", header: "Cheque", render: (r) => <span className="font-mono text-[13px] font-semibold text-accent-text">{shortId(r.id)}</span> },
              { key: "age", header: "Waiting", render: (r) => <span className="whitespace-nowrap text-fg-muted">{timeAgo(r.created_at)}</span> },
              { key: "amount", header: "Amount", align: "right", hideBelow: "sm", render: (r) => <span className="tabular font-mono">{rupees(r.amount_paise)}</span> },
              { key: "reason", header: "Why it needs review", render: (r) => (
                <div className="flex max-w-[360px] flex-wrap gap-1">
                  {reviewCategories(r.deciding_rule, r.reasons).map((c) => <Badge key={c} tone="warning">{REVIEW_CATEGORY_LABEL[c]}</Badge>)}
                  <span className="w-full truncate text-xs text-fg-muted" title={ruleName(r.deciding_rule)}>{ruleName(r.deciding_rule)}</span>
                </div>
              ) },
              { key: "mode", header: "Mode", hideBelow: "lg", render: (r) => <ModeBadge mode={r.mode} /> },
              { key: "st", header: "State", hideBelow: "md", render: (r) => r.stage === "IN_REVIEW" ? <Badge tone="warning" icon={Undo2}>Returned</Badge> : <Badge tone="neutral">New</Badge> },
            ]}
            empty={{ icon: ClipboardCheck, title: "Queue is clear", description: "No cheques are waiting for human review." }} />
        </Card>
        <Card title="Why cheques need review" subtitle="Current queue, by trigger" bodyClassName="p-5">
          {items.length ? (
            <BarList items={[...cats.entries()].sort((a, b) => b[1] - a[1]).map(([k, v]) => ({ key: k, label: REVIEW_CATEGORY_LABEL[k], value: v }))}
              onSelect={(k) => navigate(`/review?cat=${k}`)} />
          ) : <p className="text-sm text-fg-muted">{queue.loading ? "Loading…" : "Nothing in the queue."}</p>}
          <p className="mt-4 text-xs text-fg-subtle">A cheque can have several triggers. Derived from each item's deciding rule and reasons.</p>
        </Card>
      </div>
    </PageContainer>
  );
}
