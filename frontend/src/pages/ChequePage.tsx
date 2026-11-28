import { useCallback, useEffect, useState } from "react";
import { api, can, type ChequeResult, type ReplayResponse, type ReviewEntry, type Role } from "../api";
import { ChecksList, DecisionHero, FieldCards, StateLegend } from "../components/ChequeParts";
import ImageOverlay from "../components/ImageOverlay";
import { CheckerPanel, ReviewForm } from "../components/ReviewForm";
import { Badge, Button, Card, Dialog, ErrorBox, Select, Skeleton, SkeletonCard, Tabs, shortId } from "../components/ui";
import { Download, RefreshCw, ArrowRight } from "lucide-react";
import { useToast } from "../ToastContext";

export default function ChequePage({ id, role }: { id: string; role: Role }) {
  const [r, setR] = useState<ChequeResult | null>(null);
  const [run, setRun] = useState(0);
  const [history, setHistory] = useState<ReviewEntry[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [highlightField, setHighlightField] = useState<string | null>(null);
  const [expandedField, setExpandedField] = useState<string | null>(null);
  const [imageUrl, setImageUrl] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<string>("fields");
  const [replaying, setReplaying] = useState(false);
  const [replayDiff, setReplayDiff] = useState<ReplayResponse | null>(null);
  const { toast } = useToast();

  const load = useCallback(() => {
    api.cheque(id, run).then(setR).catch((e) => setErr(e.message));
    api.history(id).then(setHistory).catch(() => setHistory([]));
  }, [id, run]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!r || r.decision || r.failed) return;
    const t = setTimeout(load, 1500);
    return () => clearTimeout(t);
  }, [r, load]);

  useEffect(() => {
    let u: string | null = null;
    api.image(id).then((b) => { u = URL.createObjectURL(b); setImageUrl(u); }).catch(() => setImageUrl(null));
    return () => { if (u) URL.revokeObjectURL(u); };
  }, [id]);

  const awaitingReview = !!r && r.decision?.outcome === "NEEDS_REVIEW" && ["DECIDED", "IN_REVIEW"].includes(r.stage) && !r.review.final_outcome;
  const awaitingCheck = !!r && r.stage === "REVIEWED" && !!r.review.checker_required && !r.review.final_outcome;

  // Auto-select review/checker tab when action is awaited for the current role
  useEffect(() => {
    if (awaitingReview && can.review(role) && run === 0) setActiveTab("review");
    else if (awaitingCheck && can.check(role)) setActiveTab("checker");
  }, [awaitingReview, awaitingCheck, role, run]);

  async function download() {
    try {
      const b = await api.report(id);
      const u = URL.createObjectURL(b);
      const a = Object.assign(document.createElement("a"), { href: u, download: `cheque_${id}.pdf` });
      a.click();
      URL.revokeObjectURL(u);
      toast("success", "PDF report downloaded");
    } catch (e) {
      const msg = (e as Error).message;
      setErr(msg);
      toast("error", msg);
    }
  }

  async function handleReplay() {
    setReplaying(true);
    setErr(null);
    try {
      const diff = await api.replay(id);
      setReplayDiff(diff);
      toast("success", `Re-run #${diff.run} complete`);
      load();
    } catch (e) {
      const msg = (e as Error).message;
      setErr(msg);
      toast("error", msg);
    } finally {
      setReplaying(false);
    }
  }

  if (!r) return err ? <ErrorBox error={err} /> : (
    <div className="space-y-4">
      <Skeleton className="h-8 w-1/3" />
      <SkeletonCard />
      <div className="grid gap-4 lg:grid-cols-5">
        <div className="lg:col-span-3"><SkeletonCard /></div>
        <div className="lg:col-span-2"><SkeletonCard /></div>
      </div>
    </div>
  );

  const showReviewTab = awaitingReview && can.review(role) && run === 0;
  const showCheckerTab = awaitingCheck && can.check(role);
  const useSplitWorkspace = showReviewTab || showCheckerTab;

  const tabs = [
    ...(showReviewTab ? [{ key: "review", label: "Review & Correct" }] : []),
    ...(showCheckerTab ? [{ key: "checker", label: "Checker Decision" }] : []),
    { key: "fields", label: "Fields", count: Object.keys(r.fields).length },
    { key: "checks", label: "Checks", count: r.checks.length },
  ];

  const handleBoxClick = (name: string) => {
    setHighlightField(name);
    setExpandedField(name);
    if (useSplitWorkspace) setActiveTab("fields");
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-bold text-foreground">
          Cheque <span className="font-mono text-brand-700 dark:text-brand-400">{shortId(r.id)}</span>
        </h1>
        <Badge className="bg-surface-sunken text-foreground-muted">{r.mode}</Badge>
        <span className="text-sm text-foreground-muted">
          stage {r.stage} · received {r.created_at.replace("T", " ").slice(0, 19)}
        </span>

        {r.runs.length > 1 && (
          <Select aria-label="View run" value={String(run)} onChange={(e) => setRun(Number(e.target.value))} className="w-auto text-sm">
            {r.runs.map((x) => (
              <option key={x} value={x}>
                {x === 0 ? "Run 0 (system)" : x === r.review.review_run ? `Run ${x} (human corrections)` : `Run ${x} (re-run & compare)`}
              </option>
            ))}
          </Select>
        )}

        <div className="ml-auto flex flex-wrap items-center gap-2">
          {can.admin(role) && r.decision && (
            <Button variant="secondary" size="sm" onClick={handleReplay} disabled={replaying}>
              <RefreshCw className={`h-4 w-4 ${replaying ? "animate-spin" : ""}`} />
              {replaying ? "Re-running…" : "Re-run & compare"}
            </Button>
          )}
          <Button variant="secondary" size="sm" onClick={download}>
            <Download className="h-4 w-4" /> Download PDF
          </Button>
        </div>
      </div>

      <ErrorBox error={err} />

      {/* Decision hero banner */}
      <DecisionHero r={r} />

      {/* Main content grid: side-by-side workspace when reviewing/checking, or standard 3/2 split */}
      {useSplitWorkspace ? (
        <div className="grid gap-6 lg:grid-cols-12 items-start">
          <div className="lg:col-span-5 lg:sticky lg:top-4 space-y-4">
            <Card title="Cheque image" right={<StateLegend />}>
              <ImageOverlay
                result={r}
                imageUrl={imageUrl}
                highlightField={highlightField}
                onFieldHover={setHighlightField}
                onFieldClick={handleBoxClick}
              />
            </Card>
          </div>
          <div className="lg:col-span-7 space-y-4">
            <Tabs tabs={tabs} active={activeTab} onChange={setActiveTab} />
            {activeTab === "review" && showReviewTab && <ReviewForm r={r} onDone={load} />}
            {activeTab === "checker" && showCheckerTab && <CheckerPanel r={r} history={history} onDone={load} />}
            {activeTab === "fields" && (
              <FieldCards
                r={r}
                imageUrl={imageUrl}
                highlightField={highlightField}
                expandedField={expandedField}
                onExpandChange={setExpandedField}
                onFieldHover={setHighlightField}
              />
            )}
            {activeTab === "checks" && <ChecksList r={r} />}
          </div>
        </div>
      ) : (
        <div className="grid gap-6 lg:grid-cols-5 items-start">
          <div className="space-y-6 lg:col-span-3">
            <Card title="Cheque image" right={<StateLegend />}>
              <ImageOverlay
                result={r}
                imageUrl={imageUrl}
                highlightField={highlightField}
                onFieldHover={setHighlightField}
                onFieldClick={handleBoxClick}
              />
            </Card>
            <FieldCards
              r={r}
              imageUrl={imageUrl}
              highlightField={highlightField}
              expandedField={expandedField}
              onExpandChange={setExpandedField}
              onFieldHover={setHighlightField}
            />
          </div>
          <div className="space-y-6 lg:col-span-2">
            <ChecksList r={r} />
          </div>
        </div>
      )}

      {/* Review history timeline */}
      {history.length > 0 && (
        <Card title="Review history">
          <div className="relative pl-6 border-l-2 border-border space-y-4">
            {history.map((h, i) => (
              <div key={i} className="relative">
                <div className="absolute -left-[25px] top-1 flex h-4 w-4 items-center justify-center rounded-full bg-surface-raised border border-border">
                  <div className="h-2 w-2 rounded-full bg-brand-600 dark:bg-brand-400" />
                </div>
                <div className="flex flex-wrap items-center gap-1.5 text-sm">
                  <span className="text-foreground-muted font-tabular">{h.at.replace("T", " ").slice(0, 19)}</span>
                  <span>·</span>
                  <strong className="text-foreground">{h.by}</strong>
                  <Badge className="bg-surface-sunken text-foreground-muted">{h.action.replace("_", " ")}</Badge>
                </div>
                <p className="text-sm text-foreground-muted mt-0.5">{h.notes}</p>
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* Re-run and compare diff dialog */}
      <Dialog open={replayDiff !== null} onClose={() => setReplayDiff(null)} title={`Re-run & compare (Run #${replayDiff?.run ?? ""})`} wide>
        {replayDiff && (
          <div className="space-y-4 text-sm">
            <p className="text-xs text-foreground-muted">{replayDiff.note}</p>

            <div className="rounded-[var(--radius-md)] border border-border bg-surface-sunken p-3 flex items-center gap-3">
              <span className="font-medium text-foreground">Decision:</span>
              <Badge className="bg-surface-raised text-foreground">{replayDiff.decision.before ?? "—"}</Badge>
              <ArrowRight className="h-4 w-4 text-foreground-muted" />
              <Badge className="bg-brand-100 text-brand-800 dark:bg-brand-900 dark:text-brand-200">{replayDiff.decision.after ?? "—"}</Badge>
            </div>

            {Object.keys(replayDiff.version_changes).length > 0 && (
              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wide text-foreground-muted mb-1.5">Version changes</h4>
                <ul className="space-y-1 text-xs font-mono">
                  {Object.entries(replayDiff.version_changes).map(([k, v]) => (
                    <li key={k}>{k}: {String(v.before)} → {String(v.after)}</li>
                  ))}
                </ul>
              </div>
            )}

            <div>
              <h4 className="text-xs font-semibold uppercase tracking-wide text-foreground-muted mb-1.5">
                Fields changed ({Object.keys(replayDiff.fields_changed).length})
              </h4>
              {Object.keys(replayDiff.fields_changed).length === 0 ? (
                <p className="text-xs text-foreground-muted">No field differences from Run 0.</p>
              ) : (
                <ul className="space-y-1.5 text-xs">
                  {Object.entries(replayDiff.fields_changed).map(([k, v]) => (
                    <li key={k} className="rounded border border-border p-2 font-mono">
                      <strong>{k}</strong>: {JSON.stringify(v.before)} → {JSON.stringify(v.after)}
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div>
              <h4 className="text-xs font-semibold uppercase tracking-wide text-foreground-muted mb-1.5">
                Checks changed ({Object.keys(replayDiff.checks_changed).length})
              </h4>
              {Object.keys(replayDiff.checks_changed).length === 0 ? (
                <p className="text-xs text-foreground-muted">No check outcome differences from Run 0.</p>
              ) : (
                <ul className="space-y-1 text-xs font-mono">
                  {Object.entries(replayDiff.checks_changed).map(([k, v]) => (
                    <li key={k}>{k}: {v.before ?? "—"} → {v.after ?? "—"}</li>
                  ))}
                </ul>
              )}
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <Button variant="secondary" onClick={() => setReplayDiff(null)}>Close</Button>
              <Button onClick={() => { setRun(replayDiff.run); setReplayDiff(null); }}>Inspect Run {replayDiff.run}</Button>
            </div>
          </div>
        )}
      </Dialog>
    </div>
  );
}
