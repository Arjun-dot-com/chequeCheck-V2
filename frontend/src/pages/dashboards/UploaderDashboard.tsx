import { AlertTriangle, Ban, CheckCircle2, FileText, Loader2 } from "lucide-react";
import type { Session } from "../../api";
import { ROLE_BLURB } from "../../format";
import { countBy, useChequeSummaries } from "../../hooks/useChequeSummaries";
import { navigate } from "../../lib/router";
import { PageContainer, PageHeader, greeting } from "../../components/layout/Page";
import { Card } from "../../components/common/primitives";
import { StatCard } from "../../components/display/StatCard";
import { DataTable } from "../../components/display/DataTable";
import { chequeCol } from "../../components/display/chequeColumns";
import { UploadPanel } from "../../components/cheque/UploadPanel";
import { ScopeNote, SeeAll } from "./shared";

export default function UploaderDashboard({ s }: { s: Session }) {
  const q = useChequeSummaries({ enrich: 40 });
  const rows = q.rows ?? [];
  const L = q.loading;
  return (
    <PageContainer>
      <PageHeader eyebrow="Uploader workspace" title={`${greeting()}, ${s.username}`} description={ROLE_BLURB.uploader} />

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
        <StatCard index={0} label="Total submitted" value={rows.length} icon={FileText} loading={L} to="/cheques" />
        <StatCard index={1} label="Processing" value={countBy(rows, (r) => r.status === "processing")} icon={Loader2} tone="info" loading={L} to="/cheques?view=processing" />
        <StatCard index={2} label="Approved" value={countBy(rows, (r) => r.status === "approved")} icon={CheckCircle2} tone="success" loading={L} />
        <StatCard index={3} label="Needs review" value={countBy(rows, (r) => ["needs_review", "returned", "awaiting_checker"].includes(r.status))} icon={AlertTriangle} tone="warning" loading={L} hint="Incl. awaiting checker" />
        <StatCard index={4} label="Rejected / on hold" value={countBy(rows, (r) => ["rejected", "on_hold", "recapture", "failed"].includes(r.status))} icon={Ban} tone="danger" loading={L} hint="Incl. recapture & failed" />
      </div>
      {q.rows && <ScopeNote total={rows.length} enrich={q.enrich} enriching={q.enriching} />}

      <div className="mt-6 grid gap-6 xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
        <section aria-labelledby="up-h">
          <h2 id="up-h" className="mb-3 text-lg font-semibold text-fg">Submit a cheque</h2>
          <UploadPanel compact />
        </section>
        <section aria-labelledby="recent-h">
          <div className="mb-3 flex items-center justify-between"><h2 id="recent-h" className="text-lg font-semibold text-fg">Recent submissions</h2><SeeAll to="/cheques" /></div>
          <Card bodyClassName="">
            <DataTable caption="Recent submissions" rows={q.rows ? rows.slice(0, 7) : null} loading={L} error={q.error} onRetry={q.reload}
              rowKey={(r) => r.id} onRowClick={(r) => navigate(`/cheque/${r.id}`)} pageSize={7}
              columns={[chequeCol.id, chequeCol.submitted, chequeCol.status]}
              empty={{ icon: FileText, title: "No submissions yet", description: "Cheques you submit will appear here with their live status." }} />
          </Card>
        </section>
      </div>
    </PageContainer>
  );
}
