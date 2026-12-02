import { CheckCircle2, Cpu, Info, Layers, RefreshCw, XCircle } from "lucide-react";
import { api, type Session } from "../api";
import { dateTime, shortId, titleCase } from "../format";
import { useAsync } from "../hooks/useAsync";
import { navigate } from "../lib/router";
import { PageContainer, PageHeader, ReadOnlyBanner } from "../components/layout/Page";
import { Badge, Card, InlineAlert, Skeleton } from "../components/common/primitives";
import { Button } from "../components/common/Button";
import { ChainBadge } from "../components/display/AuditBits";

/** GET /health components + the model/rule versions recorded on the most recent decision. */
export default function SystemPage({ s }: { s: Session }) {
  const health = useAsync(() => api.health(), []);
  const latest = useAsync(async () => {
    const list = await api.list(30);
    const c = list.find((x) => x.stage !== "FAILED" && x.stage !== "RECEIVED");
    return c ? api.cheque(c.id, 0) : null;
  }, []);
  const versions = latest.data?.decision?.versions ?? null;

  return (
    <PageContainer>
      <PageHeader eyebrow={s.role === "auditor" ? "Model registry" : "System"} title="System & models"
        description="Component readiness, audit-chain integrity, and the exact model and rule versions recorded with decisions."
        actions={<Button variant="secondary" icon={RefreshCw} onClick={() => { health.reload(); latest.reload(); }} loading={health.loading && !!health.data}>Refresh</Button>} />
      <ReadOnlyBanner what="system status and model versions" />
      <div className="grid gap-6 lg:grid-cols-2">
        {health.data?.storage && health.data.storage.persistent !== true && (
          <InlineAlert tone={health.data.storage.persistent === false ? "danger" : "warning"} className="lg:col-span-2" title="Data storage">
            {health.data.storage.note}. {health.data.storage.persistent === false
              ? "Enable persistent storage for the backend (Hugging Face Space: persistent storage, mounted at /data) before relying on the audit trail."
              : "Set CHEQUECHECK_STORAGE on the server once storage persistence is confirmed."}
          </InlineAlert>
        )}
        <Card title="Component readiness" icon={Cpu} subtitle="GET /health" actions={health.data && <ChainBadge ok={health.data.audit_chain.ok} detail={health.data.audit_chain.detail} />}>
          {health.loading && !health.data ? <Skeleton className="h-48" /> : health.error ? <InlineAlert tone="danger">{health.error}</InlineAlert> : (
            <ul className="divide-y divide-line-soft">
              {Object.entries(health.data!.components).map(([k, v]) => (
                <li key={k} className="flex items-start gap-3 py-2.5">
                  {v.ready ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-success" /> : <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />}
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium text-fg">{titleCase(k)}</p>
                    {v.detail && <p className="break-words text-xs text-fg-muted">{v.detail}</p>}
                  </div>
                  <Badge tone={v.ready ? "success" : "warning"}>{v.ready ? "Ready" : "Unavailable"}</Badge>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Versions recorded on the latest decision" icon={Layers}
          subtitle={latest.data ? <>From cheque <a className="font-mono text-accent-text hover:underline" href={`#/cheque/${latest.data.id}`}>{shortId(latest.data.id)}</a> · {dateTime(latest.data.created_at)}</> : undefined}>
          {latest.loading ? <Skeleton className="h-48" /> : versions ? (
            <dl className="divide-y divide-line-soft">
              {Object.entries(versions).map(([k, v]) => (
                <div key={k} className="flex flex-wrap items-baseline justify-between gap-2 py-2">
                  <dt className="text-sm text-fg-muted">{titleCase(k)}</dt>
                  <dd className="max-w-full break-all font-mono text-xs text-fg">{v ?? <span className="text-fg-subtle">not loaded</span>}</dd>
                </div>
              ))}
            </dl>
          ) : <p className="text-sm text-fg-muted">No decided cheque yet — versions are recorded with each decision.</p>}
        </Card>
      </div>
      <InlineAlert tone="info" className="mt-6" title="About this view">
        The full model registry (training data, metrics, file hashes) lives in <span className="font-mono">models/registry.json</span> and is not exposed by the API.
        Each decision stores the versions it used; open any cheque to see them. Decision replay re-runs with the <strong>current</strong> models
        {s.role === "auditor" ? " and is restricted to the Bank Admin role." : "."}
        <div className="mt-2"><Button size="sm" variant="secondary" icon={Info} onClick={() => navigate("/cheques")}>Browse cheques</Button></div>
      </InlineAlert>
    </PageContainer>
  );
}
