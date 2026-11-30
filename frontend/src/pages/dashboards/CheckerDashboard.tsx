import { Ban, CheckCheck, ShieldCheck, Undo2, UserX } from "lucide-react";
import { api, type Session } from "../../api";
import { ROLE_BLURB, isToday, rupees, shortId, timeAgo } from "../../format";
import { useAsync } from "../../hooks/useAsync";
import { countBy, useChequeSummaries } from "../../hooks/useChequeSummaries";
import { navigate } from "../../lib/router";
import { PageContainer, PageHeader, greeting } from "../../components/layout/Page";
import { Badge, Card, InlineAlert } from "../../components/common/primitives";
import { Button } from "../../components/common/Button";
import { StatCard } from "../../components/display/StatCard";
import { DataTable } from "../../components/display/DataTable";
import { DecisionBadge } from "../../components/display/StatusBadge";
import { ScopeNote, SeeAll } from "./shared";

export default function CheckerDashboard({ s }: { s: Session }) {
  const queue = useAsync(() => api.checkerQueue(), []);
  const q = useChequeSummaries({ enrich: 40 });
  const rows = q.rows ?? [];
  const items = queue.data ?? [];
  const mine = items.filter((i) => i.proposed_by === s.username).length;
  return (
    <PageContainer>
      <PageHeader eyebrow="Checker workspace" title={`${greeting()}, ${s.username}`} description={ROLE_BLURB.checker}
        actions={<Button icon={ShieldCheck} onClick={() => navigate("/checker")}>Open pending approvals</Button>} />

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
        <StatCard index={0} label="Pending approvals" value={items.length} icon={ShieldCheck} tone="info" loading={queue.loading} to="/checker" />
        <StatCard index={1} label="Pending rejections" value={items.filter((i) => i.proposed_outcome === "REJECTED").length} icon={Ban} tone="danger" loading={queue.loading} to="/checker" hint="Proposals to reject" />
        <StatCard index={2} label="Checked today" value={countBy(rows, (r) => r.stage === "CHECKED" && isToday(r.finalAt))} icon={CheckCheck} tone="success" loading={q.loading} to="/cheques?view=checked" />
        <StatCard index={3} label="Returned to receivers" value={countBy(rows, (r) => r.stage === "IN_REVIEW")} icon={Undo2} tone="warning" loading={q.loading} hint="Currently awaiting revision" />
        <StatCard index={4} label="Checked in total" value={countBy(rows, (r) => r.stage === "CHECKED")} icon={CheckCheck} loading={q.loading} to="/cheques?view=checked" />
      </div>
      {q.rows && <ScopeNote total={rows.length} enrich={q.enrich} enriching={q.enriching} />}

      {mine > 0 && (
        <InlineAlert tone="warning" className="mt-5" title={`${mine} proposal${mine > 1 ? "s" : ""} in the queue ${mine > 1 ? "were" : "was"} made by you`}>
          You cannot check your own proposals — another checker must act on them.
        </InlineAlert>
      )}

      <Card className="mt-6" title="Awaiting independent confirmation" subtitle="Rejection proposals and high amounts are highlighted" icon={ShieldCheck}
        actions={<SeeAll to="/checker">Open workspace</SeeAll>} bodyClassName="">
        <DataTable caption="Checker queue preview" rows={queue.data ? items : null} loading={queue.loading} error={queue.error} onRetry={queue.reload}
          rowKey={(r) => r.id} onRowClick={(r) => navigate(`/checker?id=${r.id}`)} pageSize={8}
          columns={[
            { key: "id", header: "Cheque", render: (r) => <span className="font-mono text-[13px] font-semibold text-accent-text">{shortId(r.id)}</span> },
            { key: "p", header: "Proposed", render: (r) => <DecisionBadge outcome={r.proposed_outcome} /> },
            { key: "amt", header: "Amount", align: "right", sort: (r) => r.amount_paise, render: (r) => <span className="tabular font-mono">{rupees(r.amount_paise)}</span> },
            { key: "by", header: "Receiver", hideBelow: "sm", render: (r) => r.proposed_by === s.username ? <Badge tone="danger" icon={UserX}>You</Badge> : <span>{r.proposed_by ?? "—"}</span> },
            { key: "why", header: "Receiver's reason", hideBelow: "lg", render: (r) => <span className="block max-w-[320px] truncate text-fg-muted">{r.proposal.reason ?? "—"}</span> },
            { key: "age", header: "Submitted", hideBelow: "md", render: (r) => <span className="text-fg-muted">{timeAgo(r.created_at)}</span> },
          ]}
          empty={{ icon: CheckCheck, title: "Nothing awaiting confirmation", description: "Proposals that need a second person will appear here." }} />
      </Card>
    </PageContainer>
  );
}
