import { useEffect, useState } from "react";
import { api } from "../api";
import { Badge, Button, Card, EmptyState, ErrorBox, Input, Select, Skeleton, shortId } from "../components/ui";
import {
  Search, ShieldCheck, Upload, ClipboardList, Eye,
  CheckCircle2, XCircle, FileSearch, Link2, Link2Off, Activity,
} from "lucide-react";

const EVENT_ICONS: Record<string, typeof Upload> = {
  "cheque.received": Upload,
  "cheque.stage": Activity,
  "cheque.decision": ShieldCheck,
  "cheque.replay": Activity,
  "review.propose": ClipboardList,
  "review.check": CheckCircle2,
  upload: Upload,
  review: ClipboardList,
  propose: ClipboardList,
  approve: CheckCircle2,
  reject: XCircle,
  check: ShieldCheck,
};

export default function AuditPage({ id: initialId }: { id?: string }) {
  const [cid, setCid] = useState(initialId ?? "");
  const [recent, setRecent] = useState<{ id: string; created_at: string; mode: string; stage: string; final_outcome: string | null }[]>([]);
  const [data, setData] = useState<Awaited<ReturnType<typeof api.audit>> | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = (x: string) => {
    const trimmed = x.trim();
    if (!trimmed) return;
    setErr(null); setLoading(true);
    api.audit(trimmed)
      .then((d) => { setData(d); setLoading(false); })
      .catch((e) => { setData(null); setErr(e.message); setLoading(false); });
  };

  useEffect(() => {
    api.list().then(setRecent).catch(() => setRecent([]));
  }, []);

  useEffect(() => {
    if (initialId) {
      setCid(initialId);
      load(initialId);
    }
  }, [initialId]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (cid.trim()) load(cid);
  };

  return (
    <div className="space-y-6">
      {/* Search card */}
      <Card title="Audit timeline lookup">
        <form onSubmit={handleSubmit} className="flex flex-wrap gap-2">
          <div className="relative flex-1 min-w-[220px]">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-foreground-subtle" aria-hidden />
            <Input className="pl-9 font-mono" placeholder="Enter cheque ID" value={cid} onChange={(e) => setCid(e.target.value)} />
          </div>
          {recent.length > 0 && (
            <Select aria-label="Quick pick cheque" value="" onChange={(e) => { if (e.target.value) { setCid(e.target.value); load(e.target.value); } }} className="w-auto min-w-[200px]">
              <option value="">Recent cheques…</option>
              {recent.slice(0, 20).map((r) => (
                <option key={r.id} value={r.id}>
                  {shortId(r.id)} · {r.mode} · {r.final_outcome ?? r.stage}
                </option>
              ))}
            </Select>
          )}
          <Button type="submit" disabled={!cid.trim() || loading}>
            <FileSearch className="h-4 w-4" /> Show audit trail
          </Button>
        </form>
        <div className="mt-3"><ErrorBox error={err} /></div>
      </Card>

      {loading && (
        <Card>
          <div className="space-y-3">
            <Skeleton className="h-5 w-1/3" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-2/3" />
          </div>
        </Card>
      )}

      {!loading && !data && !err && (
        <Card>
          <EmptyState icon={FileSearch} title="Select a cheque to inspect its audit chain" description="Choose a recent cheque from the dropdown or enter a cheque ID above." />
        </Card>
      )}

      {data && (
        <>
          {/* Chain verification badge */}
          <div className="flex flex-wrap items-center gap-3">
            {data.chain.ok ? (
              <Badge className="bg-[var(--color-outcome-pass-bg)] text-[var(--color-outcome-pass-text)] px-3 py-1 text-xs">
                <Link2 className="h-3.5 w-3.5" /> Hash chain verified — {data.chain.detail}
              </Badge>
            ) : (
              <Badge className="bg-[var(--color-outcome-fail-verified-bg)] text-[var(--color-outcome-fail-verified-text)] px-3 py-1 text-xs">
                <Link2Off className="h-3.5 w-3.5" /> Hash chain BROKEN at row {data.chain.first_bad_row}
              </Badge>
            )}
          </div>

          {/* Timeline */}
          <Card title={`Events (${data.events.length})`}>
            {data.events.length === 0 ? (
              <EmptyState icon={FileSearch} title="No events" description="This cheque has no audit events yet." />
            ) : (
              <div className="relative pl-8 space-y-6">
                <div className="absolute left-3 top-2 bottom-2 w-0.5 bg-border" />

                {data.events.map((e) => {
                  const Icon = EVENT_ICONS[e.action] ?? Eye;
                  return (
                    <div key={e.id} className="relative">
                      <div className="absolute -left-[25px] top-0.5 flex h-6 w-6 items-center justify-center rounded-full bg-surface-raised border-2 border-border">
                        <Icon className="h-3 w-3 text-brand-600 dark:text-brand-400" aria-hidden />
                      </div>

                      <div>
                        <div className="flex flex-wrap items-center gap-2 text-sm">
                          <span className="text-foreground-muted font-tabular">{e.at.replace("T", " ").slice(0, 23)}</span>
                          <strong className="text-foreground">{e.actor}</strong>
                          <Badge className="bg-surface-sunken text-foreground-muted font-mono">{e.action}</Badge>
                        </div>
                        <div className="mt-1.5 rounded-[var(--radius-sm)] bg-surface-sunken p-2.5 text-xs font-mono text-foreground-muted break-all">
                          {JSON.stringify(e.payload)}
                        </div>
                        <div className="mt-1 text-[11px] font-mono text-foreground-subtle">
                          hash {e.hash.slice(0, 16)}…
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
