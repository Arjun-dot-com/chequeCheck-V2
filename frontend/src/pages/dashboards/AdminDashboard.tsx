import { Activity, ClipboardList, Cpu, FileText, Hourglass, Landmark, Link2, Link2Off, Loader2, ScrollText, ShieldCheck, Upload, XCircle } from "lucide-react";
import { api, type Session } from "../../api";
import { ROLE_BLURB, dateTime, ruleName, shortId, titleCase } from "../../format";
import { useAsync } from "../../hooks/useAsync";
import { countBy, useChequeSummaries } from "../../hooks/useChequeSummaries";
import { navigate } from "../../lib/router";
import { PageContainer, PageHeader, greeting } from "../../components/layout/Page";
import { Badge, Card, Skeleton } from "../../components/common/primitives";
import { Button } from "../../components/common/Button";
import { StatCard } from "../../components/display/StatCard";
import { BarList } from "../../components/display/Distribution";
import { OutcomeDistribution, ScopeNote, SeeAll } from "./shared";

export default function AdminDashboard({ s }: { s: Session }) {
  const q = useChequeSummaries({ enrich: 60 });
  const health = useAsync(() => api.health(), []);
  const audit = useAsync(() => api.auditLog(8), []);
  const reviewQ = useAsync(() => api.reviewQueue(), []);
  const checkQ = useAsync(() => api.checkerQueue(), []);
  const rows = q.rows ?? [];
  const paying = rows.filter((r) => r.mode === "paying" && r.enriched);
  const acc = ["AC-01", "AC-02", "AC-03", "AC-04", "AC-05", "AC-06", "SG-01"].map((id) => ({
    key: id, label: `${id} · ${ruleName(id)}`,
    value: paying.filter((r) => r.checks.some((c) => c.rule_id === id && (c.outcome === "fail_verified" || c.outcome === "fail_unverified"))).length,
  }));

  return (
    <PageContainer>
      <PageHeader eyebrow="Bank administration" title={`${greeting()}, ${s.username}`} description={ROLE_BLURB.bank_admin}
        actions={<><Button variant="secondary" icon={Landmark} onClick={() => navigate("/accounts")}>Account checks</Button><Button icon={Upload} onClick={() => navigate("/upload")}>Upload cheque</Button></>} />

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <StatCard index={0} label="Cheques" value={rows.length} icon={FileText} loading={q.loading} to="/cheques" />
        <StatCard index={1} label="Awaiting review" value={reviewQ.data?.length ?? 0} icon={ClipboardList} tone="warning" loading={reviewQ.loading} to="/review" />
        <StatCard index={2} label="Awaiting checker" value={checkQ.data?.length ?? 0} icon={Hourglass} tone="info" loading={checkQ.loading} to="/checker" />
        <StatCard index={3} label="Paying-bank cheques" value={countBy(rows, (r) => r.mode === "paying")} icon={Landmark} tone="violet" loading={q.loading} to="/accounts" hint="Run against mock core bank" />
        <StatCard index={4} label="Processing" value={countBy(rows, (r) => r.status === "processing")} icon={Loader2} tone="info" loading={q.loading} />
        <StatCard index={5} label="Failed" value={countBy(rows, (r) => r.status === "failed")} icon={XCircle} tone="danger" loading={q.loading} />
      </div>
      {q.rows && <ScopeNote total={rows.length} enrich={q.enrich} enriching={q.enriching} />}

      <div className="mt-6 grid gap-6 lg:grid-cols-2 xl:grid-cols-3">
        <Card title="Status distribution" icon={Activity} className="xl:col-span-2">
          {q.loading ? <Skeleton className="h-24" /> : <OutcomeDistribution rows={rows} />}
        </Card>
        <Card title="System health" icon={Cpu} actions={<SeeAll to="/system">Details</SeeAll>}>
          {health.loading ? <Skeleton className="h-32" /> : health.data ? (
            <ul className="space-y-2">
              {Object.entries(health.data.components).map(([k, v]) => (
                <li key={k} className="flex items-center justify-between gap-2 text-sm">
                  <span className="text-fg">{titleCase(k)}</span>
                  <Badge tone={v.ready ? "success" : "warning"} icon={v.ready ? ShieldCheck : XCircle}>{v.ready ? "Ready" : "Unavailable"}</Badge>
                </li>
              ))}
              <li className="flex items-center justify-between gap-2 border-t border-line-soft pt-2 text-sm">
                <span className="text-fg">Audit hash chain</span>
                <Badge tone={health.data.audit_chain.ok ? "success" : "danger"} icon={health.data.audit_chain.ok ? Link2 : Link2Off}>{health.data.audit_chain.ok ? "Verified" : "Broken"}</Badge>
              </li>
            </ul>
          ) : <p className="text-sm text-danger">{health.error}</p>}
        </Card>
        <Card title="Account-check findings" subtitle={`Failures among ${paying.length} resolved paying-bank cheques`} icon={Landmark} actions={<SeeAll to="/accounts" />}>
          {q.loading ? <Skeleton className="h-40" /> : paying.length ? <BarList items={acc} /> : <p className="text-sm text-fg-muted">No paying-bank cheques processed yet.</p>}
        </Card>
        <Card title="Recent activity" subtitle="Latest entries in the audit log" icon={ScrollText} className="xl:col-span-2" actions={<SeeAll to="/audit" />} bodyClassName="p-2">
          {audit.loading ? <Skeleton className="m-3 h-40" /> : (
            <ul className="divide-y divide-line-soft">
              {(audit.data ?? []).map((e) => {
                const cid = e.entity.startsWith("cheque:") ? e.entity.slice(7) : null;
                return (
                  <li key={e.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2.5 text-sm">
                    <span className="tabular w-36 shrink-0 text-xs text-fg-muted">{dateTime(e.at)}</span>
                    <Badge tone="neutral" className="font-mono">{e.action}</Badge>
                    <span className="text-fg-muted">by <span className="text-fg">{e.actor}</span></span>
                    {cid && <a href={`#/cheque/${cid}`} className="ml-auto font-mono text-xs text-accent-text hover:underline">{shortId(cid)}</a>}
                  </li>
                );
              })}
              {!audit.data?.length && <li className="px-3 py-6 text-center text-sm text-fg-muted">{audit.error ?? "No audit events yet."}</li>}
            </ul>
          )}
        </Card>
      </div>
    </PageContainer>
  );
}
