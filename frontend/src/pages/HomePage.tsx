import { useEffect, useState } from "react";
import { api, can, session } from "../api";
import { Badge, Button, Card, EmptyState, ErrorBox, shortId, Skeleton } from "../components/ui";
import { DECISION_STYLE } from "../format";
import {
  FileText, ClipboardList, AlertTriangle, CheckCircle2, XCircle, Clock, Upload,
  ArrowRight, Inbox, ShieldCheck, FileSearch,
} from "lucide-react";

type ListItem = Awaited<ReturnType<typeof api.list>>[number];

const DECISION_BADGES: Record<string, { icon: typeof CheckCircle2; className: string }> = {
  APPROVED: { icon: CheckCircle2, className: "bg-[var(--color-decision-approved-bg)] text-[var(--color-decision-approved)]" },
  REJECTED: { icon: XCircle, className: "bg-[var(--color-decision-rejected-bg)] text-[var(--color-decision-rejected)]" },
  NEEDS_REVIEW: { icon: AlertTriangle, className: "bg-[var(--color-decision-needs-review-bg)] text-[var(--color-decision-needs-review)]" },
  ON_HOLD: { icon: Clock, className: "bg-[var(--color-decision-on-hold-bg)] text-[var(--color-decision-on-hold)]" },
  RECAPTURE: { icon: XCircle, className: "bg-[var(--color-decision-recapture-bg)] text-[var(--color-decision-recapture)]" },
};

function DecisionBadge({ outcome, stage }: { outcome: string | null; stage: string }) {
  if (outcome) {
    const cfg = DECISION_BADGES[outcome];
    if (!cfg) return <Badge className="bg-surface-sunken text-foreground-muted">{outcome}</Badge>;
    const Icon = cfg.icon;
    return <Badge className={cfg.className}><Icon className="h-3 w-3 shrink-0" aria-hidden /> {DECISION_STYLE[outcome]?.title ?? outcome}</Badge>;
  }
  if (stage === "IN_REVIEW") {
    return <Badge className="bg-[var(--color-decision-needs-review-bg)] text-[var(--color-decision-needs-review)]"><AlertTriangle className="h-3 w-3" /> In review</Badge>;
  }
  if (stage === "REVIEWED") {
    return <Badge className="bg-[var(--color-decision-on-hold-bg)] text-[var(--color-decision-on-hold)]"><Clock className="h-3 w-3" /> Awaiting checker</Badge>;
  }
  if (stage === "FAILED") {
    return <Badge className="bg-[var(--color-decision-rejected-bg)] text-[var(--color-decision-rejected)]"><XCircle className="h-3 w-3" /> Failed</Badge>;
  }
  return <Badge className="bg-surface-sunken text-foreground-muted">{stage}</Badge>;
}

function StatCard({ icon: Icon, label, value, color, hint }: { icon: typeof FileText; label: string; value: number; color: string; hint?: string }) {
  return (
    <div className="rounded-[var(--radius-lg)] border border-border bg-surface-raised p-4 shadow-[var(--shadow-card)] hover:shadow-[var(--shadow-raised)] transition-shadow">
      <div className="flex items-center gap-3">
        <div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-[var(--radius-md)] ${color}`}>
          <Icon className="h-5 w-5" aria-hidden />
        </div>
        <div className="min-w-0">
          <div className="text-2xl font-bold font-tabular text-foreground">{value}</div>
          <div className="text-xs text-foreground-muted truncate">{label}</div>
          {hint && <div className="text-[10px] text-foreground-subtle truncate">{hint}</div>}
        </div>
      </div>
    </div>
  );
}

export default function HomePage() {
  const [rows, setRows] = useState<ListItem[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    api.list().then((r) => { setRows(r); setLoading(false); }).catch((e) => { setErr(e.message); setLoading(false); });
  }, []);

  const s = session.get();
  const counts = {
    total: rows.length,
    needsReview: rows.filter((r) => !r.final_outcome && ["DECIDED", "IN_REVIEW", "REVIEWED"].includes(r.stage)).length,
    rejected: rows.filter((r) => r.final_outcome === "REJECTED").length,
    onHold: rows.filter((r) => r.final_outcome === "ON_HOLD").length,
    approved: rows.filter((r) => r.final_outcome === "APPROVED").length,
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-sm text-foreground-muted">
            CTS-2010 review assistant — inspect extracted fields, validation checks, and human review proposals.
          </p>
        </div>
        {s && (
          <div className="flex flex-wrap gap-2">
            {can.upload(s.role) && (
              <Button variant="primary" size="sm" onClick={() => { location.hash = "#/upload"; }}>
                <Upload className="h-4 w-4" /> Upload cheque
              </Button>
            )}
            {can.review(s.role) && (
              <Button variant="secondary" size="sm" onClick={() => { location.hash = "#/review"; }}>
                <ClipboardList className="h-4 w-4" /> Review queue
              </Button>
            )}
            {can.check(s.role) && (
              <Button variant="secondary" size="sm" onClick={() => { location.hash = "#/checker"; }}>
                <ShieldCheck className="h-4 w-4" /> Checker queue
              </Button>
            )}
            {can.audit(s.role) && (
              <Button variant="secondary" size="sm" onClick={() => { location.hash = "#/audit"; }}>
                <FileSearch className="h-4 w-4" /> Audit trail
              </Button>
            )}
          </div>
        )}
      </div>

      {/* Stats from GET /cheques */}
      <div className="grid gap-4 grid-cols-2 md:grid-cols-3 lg:grid-cols-5">
        <StatCard icon={FileText} label="Total cheques" value={counts.total} color="bg-brand-100 text-brand-700 dark:bg-brand-900 dark:text-brand-300" />
        <StatCard icon={ClipboardList} label="Needs review / open" value={counts.needsReview} color="bg-[var(--color-decision-needs-review-bg)] text-[var(--color-decision-needs-review)]" hint="No final outcome yet" />
        <StatCard icon={XCircle} label="Rejected" value={counts.rejected} color="bg-[var(--color-decision-rejected-bg)] text-[var(--color-decision-rejected)]" />
        <StatCard icon={Clock} label="On hold" value={counts.onHold} color="bg-[var(--color-decision-on-hold-bg)] text-[var(--color-decision-on-hold)]" />
        <StatCard icon={CheckCircle2} label="Approved" value={counts.approved} color="bg-[var(--color-decision-approved-bg)] text-[var(--color-decision-approved)]" />
      </div>

      {/* Recent cheques table */}
      <Card title="Recent cheques">
        <ErrorBox error={err} />
        {loading ? (
          <div className="space-y-3">
            <Skeleton className="h-5 w-full" />
            <Skeleton className="h-5 w-full" />
            <Skeleton className="h-5 w-2/3" />
          </div>
        ) : rows.length === 0 ? (
          <EmptyState
            icon={Inbox}
            title="No cheques yet"
            description="Upload a cheque image to start automated field extraction and rule checks."
            action={s && can.upload(s.role) ? (
              <Button size="sm" onClick={() => { location.hash = "#/upload"; }}>
                <Upload className="h-4 w-4" /> Upload cheque
              </Button>
            ) : undefined}
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-foreground-muted border-b border-border">
                  <th className="py-2.5 pr-3 font-medium">ID</th>
                  <th className="py-2.5 pr-3 font-medium">Received</th>
                  <th className="py-2.5 pr-3 font-medium">Mode</th>
                  <th className="py-2.5 pr-3 font-medium">Stage</th>
                  <th className="py-2.5 font-medium">Outcome</th>
                  <th className="py-2.5 w-8"></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id}
                    onClick={() => { location.hash = `#/cheque/${r.id}`; }}
                    className="border-t border-border-muted hover:bg-surface-sunken transition-colors group cursor-pointer">
                    <td className="py-2.5 pr-3">
                      <a className="font-mono text-sm text-brand-700 dark:text-brand-400 hover:underline font-medium"
                        href={`#/cheque/${r.id}`} onClick={(e) => e.stopPropagation()}>
                        {shortId(r.id)}
                      </a>
                    </td>
                    <td className="py-2.5 pr-3 text-foreground-muted whitespace-nowrap font-tabular">{r.created_at.replace("T", " ").slice(0, 19)}</td>
                    <td className="py-2.5 pr-3">
                      <Badge className="bg-surface-sunken text-foreground-muted">{r.mode}</Badge>
                    </td>
                    <td className="py-2.5 pr-3 text-xs font-mono text-foreground-muted">{r.stage}</td>
                    <td className="py-2.5"><DecisionBadge outcome={r.final_outcome} stage={r.stage} /></td>
                    <td className="py-2.5 text-right">
                      <a href={`#/cheque/${r.id}`} aria-label={`Inspect ${shortId(r.id)}`}
                        onClick={(e) => e.stopPropagation()}
                        className="inline-flex opacity-0 group-hover:opacity-100 focus:opacity-100 transition-opacity text-foreground-muted hover:text-foreground">
                        <ArrowRight className="h-4 w-4" />
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
