import { Activity, AlertTriangle, Ban, CheckCircle2, FileText, Gavel, Link2, Link2Off, PauseCircle, RefreshCcw, ScrollText, Users } from "lucide-react";
import { api, type Session } from "../../api";
import { ROLE_BLURB, dateTime, shortId } from "../../format";
import { useAsync } from "../../hooks/useAsync";
import { countBy, useChequeSummaries } from "../../hooks/useChequeSummaries";
import { navigate } from "../../lib/router";
import { PageContainer, PageHeader, ReadOnlyBanner, greeting } from "../../components/layout/Page";
import { Badge, Card, Skeleton } from "../../components/common/primitives";
import { Button } from "../../components/common/Button";
import { StatCard } from "../../components/display/StatCard";
import { OutcomeDistribution, ScopeNote, SeeAll } from "./shared";

export default function AuditorDashboard({ s }: { s: Session }) {
  const q = useChequeSummaries({ enrich: 80 });
  const health = useAsync(() => api.health(), []);
  const audit = useAsync(() => api.auditLog(10), []);
  const rows = q.rows ?? [];
  const decided = rows.filter((r) => r.systemOutcome || r.final_outcome);
  const humanTouched = countBy(rows, (r) => !!r.proposed || !!r.final_outcome || r.stage === "REVIEWED" || r.stage === "IN_REVIEW" || r.stage === "CHECKED");
  const overridden = countBy(rows, (r) => !!r.final_outcome && !!r.systemOutcome && r.final_outcome !== r.systemOutcome);
  const chain = health.data?.audit_chain;
  const L = q.loading;

  return (
    <PageContainer>
      <PageHeader eyebrow="Audit & compliance" title={`${greeting()}, ${s.username}`} description={ROLE_BLURB.auditor}
        actions={<Button icon={ScrollText} onClick={() => navigate("/audit")}>Open audit log</Button>} />
      <ReadOnlyBanner what="every cheque, decision, review and audit record" />

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <StatCard index={0} label="Cheques on record" value={rows.length} icon={FileText} loading={L} to="/cheques" />
        <StatCard index={1} label="Approved" value={countBy(rows, (r) => r.status === "approved")} icon={CheckCircle2} tone="success" loading={L} />
        <StatCard index={2} label="Needs review" value={countBy(rows, (r) => ["needs_review", "returned", "awaiting_checker"].includes(r.status))} icon={AlertTriangle} tone="warning" loading={L} />
        <StatCard index={3} label="Rejected" value={countBy(rows, (r) => r.status === "rejected")} icon={Ban} tone="danger" loading={L} />
        <StatCard index={4} label="On hold" value={countBy(rows, (r) => r.status === "on_hold")} icon={PauseCircle} tone="violet" loading={L} />
        <StatCard index={5} label="Recapture requested" value={countBy(rows, (r) => r.status === "recapture")} icon={RefreshCcw} tone="neutral" loading={L} />
        <StatCard index={6} label="Human review rate" value={decided.length ? `${Math.round((humanTouched / decided.length) * 100)}%` : "—"} icon={Users} tone="info" loading={L}
          hint={`${humanTouched} of ${decided.length} decided cheques`} />
        <StatCard index={7} label="Audit chain" value={chain ? (chain.ok ? "Verified" : "Broken") : "—"} icon={chain?.ok === false ? Link2Off : Link2} tone={chain?.ok === false ? "danger" : "success"}
          loading={health.loading} hint={chain?.detail} />
      </div>
      {q.rows && <ScopeNote total={rows.length} enrich={q.enrich} enriching={q.enriching} />}

      <div className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        <Card title="Outcome distribution" subtitle="Human final outcome where one exists, otherwise the system decision" icon={Activity}>
          {L ? <Skeleton className="h-24" /> : <OutcomeDistribution rows={rows} />}
          <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-line-soft pt-4 text-sm">
            <Gavel className="h-4 w-4 text-fg-muted" />
            <span className="text-fg-muted">Human final outcome differs from the system decision on</span>
            <span className="tabular font-semibold text-fg">{overridden}</span><span className="text-fg-muted">cheque(s).</span>
            <Button size="sm" variant="ghost" onClick={() => navigate("/cheques?view=final")}>Examine decisions</Button>
          </div>
        </Card>
        <Card title="Latest audit events" icon={ScrollText} actions={<SeeAll to="/audit" />} bodyClassName="p-2">
          {audit.loading ? <Skeleton className="m-3 h-48" /> : (
            <ol className="divide-y divide-line-soft">
              {(audit.data ?? []).map((e) => {
                const cid = e.entity.startsWith("cheque:") ? e.entity.slice(7) : null;
                return (
                  <li key={e.id} className="px-3 py-2.5 text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="tabular font-mono text-xs text-fg-subtle">#{e.id}</span>
                      <Badge tone="neutral" className="font-mono">{e.action}</Badge>
                      {cid && <a href={`#/audit/${cid}`} className="ml-auto font-mono text-xs text-accent-text hover:underline">{shortId(cid)}</a>}
                    </div>
                    <p className="mt-0.5 text-xs text-fg-muted">{dateTime(e.at)} · {e.actor}</p>
                  </li>
                );
              })}
            </ol>
          )}
        </Card>
      </div>
    </PageContainer>
  );
}
