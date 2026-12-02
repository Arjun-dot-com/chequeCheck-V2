import { useCallback, useEffect, useState, type ReactNode } from "react";
import { ClipboardCheck, Cpu, Download, FileSearch, GitCompare, History, Image as ImageIcon, ListChecks, Route as RouteIcon, ScanText, ShieldCheck } from "lucide-react";
import { api, can, type ChequeResult, type ReplayResponse, type Session } from "../api";
import { dateTime, shortId, statusFromResult, TERMINAL_STAGES } from "../format";
import { useAsync, useBlobUrl } from "../hooks/useAsync";
import { useChequeEvents } from "../hooks/useChequeEvents";
import { useMedia } from "../hooks/useMedia";
import { navigate, setQuery, useRoute } from "../lib/router";
import { useToast } from "../context/ToastContext";
import { PageContainer, PageHeader, ReadOnlyBanner } from "../components/layout/Page";
import { Button } from "../components/common/Button";
import { Badge, Card, CopyButton, InlineAlert, KeyValue, SelectInput, Skeleton, Tabs, Tooltip } from "../components/common/primitives";
import { ModeBadge, StatusBadge } from "../components/display/StatusBadge";
import { ChequeImageViewer } from "../components/cheque/ChequeImageViewer";
import { FieldList } from "../components/cheque/FieldPanel";
import { ValidationFindings } from "../components/cheque/ValidationFindings";
import { DecisionPanel, RiskBand } from "../components/cheque/DecisionPanel";
import { ProcessingTimeline } from "../components/cheque/ProcessingTimeline";
import { ReplayDialog } from "../components/cheque/ReplayDialog";
import { FormatCard } from "../components/cheque/FormatCard";
import { CorrectionEditor } from "../components/review/CorrectionEditor";
import { CheckerApprovalPanel } from "../components/review/CheckerApprovalPanel";
import { ReviewHistory } from "../components/review/ReviewHistory";
import { ReviewActions } from "../components/review/ReviewActions";
import { ChequeLifecycle } from "../components/cheque/ChequeLifecycle";
import { Uploader } from "../components/display/Person";

/** Panels side by side on wide screens; a tabbed arrangement on smaller ones (one instance of each panel either way). */
function Workspace({ panels }: { panels: { key: string; label: string; icon: typeof ImageIcon; node: ReactNode; span?: string }[] }) {
  const three = useMedia("(min-width: 1760px)");
  const two = useMedia("(min-width: 1100px)");
  const [tab, setTab] = useState(panels[panels.length - 1].key);
  if (three) {
    return (
      <div className="grid grid-cols-12 items-start gap-5">
        {panels.map((p, i) => (
          <div key={p.key} className={`${p.span ?? "col-span-4"} ${i === 0 ? "sticky top-4" : ""}`}>{p.node}</div>
        ))}
      </div>
    );
  }
  if (two) {
    // Image keeps a usable width: image + middle panel stacked on the left, the action/last panel on the right.
    return (
      <div className="grid grid-cols-12 items-start gap-5">
        <div className="col-span-7 space-y-5">{panels[0].node}{panels.slice(1, -1).map((p) => <div key={p.key}>{p.node}</div>)}</div>
        <div className="col-span-5">{panels[panels.length - 1].node}</div>
      </div>
    );
  }
  return (
    <div className="space-y-4">
      <Tabs label="Workspace panels" active={tab} onChange={setTab} tabs={panels.map((p) => ({ key: p.key, label: p.label, icon: p.icon }))} />
      {panels.find((p) => p.key === tab)?.node}
    </div>
  );
}

export default function ChequePage({ id, s }: { id: string; s: Session }) {
  const route = useRoute();
  const runQuery = route.query.get("run");
  const run = Number(runQuery ?? 0) || 0;
  const { toast } = useToast();
  const [r, setR] = useState<ChequeResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);
  const [replaying, setReplaying] = useState(false);
  const [diff, setDiff] = useState<ReplayResponse | null>(null);
  const [tick, setTick] = useState(0);

  const load = useCallback(() => setTick((t) => t + 1), []);
  useEffect(() => {
    let alive = true;
    api.cheque(id, run).then((x) => { if (alive) { setR(x); setErr(null); } }).catch((e: Error) => alive && setErr(e.message));
    return () => { alive = false; };
  }, [id, run, tick]);

  const history = useAsync(() => api.history(id), [id, tick]);
  const lifecycle = useAsync(() => api.chequeActivity(id), [id, tick]);
  // After a manual format override reviewers work from the re-processed run: open it unless a run was chosen explicitly.
  useEffect(() => {
    if (r && runQuery === null && r.review.base_run) setQuery({ run: String(r.review.base_run) });
  }, [r, runQuery]);
  const originalNeeded = !!r && (r.run !== 0 || (r.stage === "REVIEWED" && r.review.review_run !== null));
  const original = useAsync(() => (originalNeeded ? api.cheque(id, 0) : Promise.resolve(null)), [id, originalNeeded, tick]);
  // Checker examines the receiver's corrected run when there is one.
  const reviewRun = useAsync(() => (r && r.stage === "REVIEWED" && r.review.review_run && run === 0 ? api.cheque(id, r.review.review_run) : Promise.resolve(null)),
    [id, r?.stage, r?.review.review_run, run, tick]);
  const img = useBlobUrl(() => api.image(id), id);
  const events = useChequeEvents(id);

  // When the live stream reaches a terminal stage, refresh the result once (no polling timers).
  useEffect(() => {
    if (events.status === "done" && r && !TERMINAL_STAGES.includes(r.stage)) load();
  }, [events.status, r, load]);

  async function download() {
    setDownloading(true);
    try {
      const b = await api.report(id);
      const u = URL.createObjectURL(b);
      Object.assign(document.createElement("a"), { href: u, download: `cheque_${id}.pdf` }).click();
      window.setTimeout(() => URL.revokeObjectURL(u), 1000);
      toast("success", "Report downloaded", `cheque_${shortId(id)}.pdf`);
    } catch (e) { toast("error", "Report could not be generated", (e as Error).message); }
    finally { setDownloading(false); }
  }
  async function replay() {
    setReplaying(true);
    try { setDiff(await api.replay(id)); load(); toast("success", "Re-run complete", "Compare the result with the original decision."); }
    catch (e) { toast("error", "Re-run failed", (e as Error).message); }
    finally { setReplaying(false); }
  }

  if (!r) {
    return (
      <PageContainer wide>
        {err ? <InlineAlert tone="danger" title="Cheque could not be loaded" action={<Button size="sm" variant="secondary" onClick={load}>Retry</Button>}>{err}</InlineAlert> : (
          <><Skeleton className="mb-2 h-4 w-32" /><Skeleton className="mb-6 h-8 w-80" /><Skeleton className="mb-5 h-24 rounded-[12px]" />
            <div className="grid gap-5 xl:grid-cols-3"><Skeleton className="h-96 rounded-[12px]" /><Skeleton className="h-96 rounded-[12px]" /><Skeleton className="h-96 rounded-[12px]" /></div></>
        )}
      </PageContainer>
    );
  }

  const status = statusFromResult(r);
  const awaitingReview = r.review.awaiting_review ?? (r.decision?.outcome === "NEEDS_REVIEW" && ["DECIDED", "IN_REVIEW"].includes(r.stage) && !r.review.final_outcome);
  const awaitingCheck = r.stage === "REVIEWED" && !!r.review.checker_required && !r.review.final_outcome;
  const baseRun = r.review.base_run ?? 0;
  const reviewMode = awaitingReview && can.review(s.role) && run === baseRun;
  const checkMode = awaitingCheck && can.check(s.role) && run === baseRun;
  const canOverrideFormat = can.formatOverride(s.role) && ["DECIDED", "IN_REVIEW"].includes(r.stage) && !r.review.final_outcome;
  const shown = checkMode && reviewRun.data ? reviewRun.data : r;
  const runLabel = (x: number) => x === 0 ? "Run 0 — original system run" : x === r.review.review_run ? `Run ${x} — receiver corrections`
    : x === r.review.base_run ? `Run ${x} — after manual format selection` : `Run ${x} — re-run & compare`;

  const imagePanel = (
    <Card title="Cheque image" icon={ImageIcon} bodyClassName="p-4">
      <ChequeImageViewer result={shown} imageUrl={img.url} imageError={img.error} selected={selected} onSelect={(f) => setSelected((x) => (x === f ? null : f))} />
    </Card>
  );
  const fieldsPanel = (
    <Card title={`Extracted information${shown.run ? ` · run ${shown.run}` : ""}`} subtitle={checkMode && reviewRun.data ? "Receiver-corrected values; originals shown struck through" : undefined} icon={ScanText} bodyClassName="p-4">
      <FieldList r={shown} original={shown.run !== 0 ? original.data : null} selected={selected} onSelect={setSelected} imageUrl={img.url} />
    </Card>
  );
  const findingsPanel = (
    <Card title="Validation findings" icon={ListChecks} bodyClassName="p-4">
      <ValidationFindings checks={shown.checks} />
    </Card>
  );

  return (
    <PageContainer wide>
      <PageHeader
        eyebrow={reviewMode ? "Review workspace" : checkMode ? "Checker workspace" : "Cheque inspection"}
        title={<span className="flex flex-wrap items-center gap-2">Cheque <span className="font-mono text-accent-text">{shortId(r.id)}</span></span>}
        meta={<>
          <StatusBadge status={status} withHelp />
          <ModeBadge mode={r.mode} />
          <span className="text-sm text-fg-muted">Submitted {dateTime(r.created_at)}</span>
          <span className="flex items-center gap-1.5 text-sm text-fg-muted">by <Uploader u={r.uploaded_by} /></span>
          <span className="flex items-center text-xs text-fg-subtle"><span className="font-mono">{r.id}</span><CopyButton value={r.id} label="Copy full cheque ID" /></span>
        </>}
        actions={<>
          {r.runs.length > 1 && (
            <div className="w-64"><SelectInput aria-label="Run to display" value={String(run)} onChange={(e) => setQuery({ run: e.target.value === "0" && !r.review.base_run ? null : e.target.value })}>
              {r.runs.map((x) => <option key={x} value={x}>{runLabel(x)}</option>)}
            </SelectInput></div>
          )}
          {can.audit(s.role) && <Button variant="secondary" icon={FileSearch} onClick={() => navigate(`/audit/${id}`)}>Audit trail</Button>}
          {can.admin(s.role) ? (
            <Button variant="secondary" icon={GitCompare} onClick={replay} loading={replaying} loadingText="Re-running…" disabled={!r.decision}>Re-run & compare</Button>
          ) : s.role === "auditor" ? (
            <Tooltip content="Decision replay (POST /replay) is restricted to the Bank Admin role by the server.">
              <span><Button variant="secondary" icon={GitCompare} disabled>Re-run & compare</Button></span>
            </Tooltip>
          ) : null}
          <Button icon={Download} onClick={download} loading={downloading} loadingText="Generating PDF…" disabled={!r.decision}>Download report</Button>
        </>} />

      {s.role === "auditor" && <ReadOnlyBanner what="this cheque, its provenance and its decisions" />}
      {awaitingCheck && can.check(s.role) && run !== baseRun && <InlineAlert tone="info" className="mb-5" title="Viewing a different run">Switch back to run {baseRun} to act on the pending proposal.</InlineAlert>}
      {awaitingReview && can.review(s.role) && run !== baseRun && <InlineAlert tone="info" className="mb-5" title="Viewing a different run">Reviews are made on run {baseRun}.</InlineAlert>}

      <Card className="mb-5" bodyClassName="p-5"><ProcessingTimeline events={events.events} status={events.status} currentStage={r.stage} /></Card>

      <div className="mb-5 grid gap-5 lg:grid-cols-[minmax(0,1fr)_340px]">
        <DecisionPanel r={r} />
        <div className="space-y-4">
          <FormatCard info={r.format} override={canOverrideFormat ? { chequeId: id, onDone: () => { setQuery({ run: null }); load(); } } : undefined} />
          <RiskBand risk={r.risk} />
          {r.decision && (
            <div className="rounded-[10px] border border-line bg-surface p-3.5 text-sm">
              <p className="mb-2 flex items-center gap-1.5 text-[13px] font-semibold text-fg"><Cpu className="h-4 w-4 text-fg-muted" />Recorded versions</p>
              <KeyValue cols={1} items={Object.entries(r.decision.versions).filter(([, v]) => v).slice(0, 8).map(([k, v]) => ({ k, v: String(v), mono: true }))} />
            </div>
          )}
        </div>
      </div>

      {reviewMode ? (
        <Workspace panels={[
          { key: "image", label: "Image", icon: ImageIcon, node: imagePanel, span: "col-span-4" },
          { key: "fields", label: "Fields & findings", icon: ScanText, span: "col-span-4", node: <div className="space-y-5">{fieldsPanel}{findingsPanel}</div> },
          { key: "review", label: "Correct & propose", icon: ClipboardCheck, span: "col-span-4",
            node: <div className="space-y-4">
              <ReviewActions chequeId={id} s={s} lifecycle={lifecycle.data} canStart canRemark={can.remark(s.role)} onDone={load} />
              <Card title="Correct & propose" subtitle="Maker step" icon={ClipboardCheck} bodyClassName="p-4"><CorrectionEditor r={r} onDone={load} /></Card></div> },
        ]} />
      ) : checkMode ? (
        <Workspace panels={[
          { key: "image", label: "Image", icon: ImageIcon, node: imagePanel, span: "col-span-4" },
          { key: "fields", label: "Fields & findings", icon: ScanText, span: "col-span-4", node: <div className="space-y-5">{fieldsPanel}{findingsPanel}</div> },
          { key: "check", label: "Checker decision", icon: ShieldCheck, span: "col-span-4",
            node: <div className="space-y-4">
              <ReviewActions chequeId={id} s={s} lifecycle={lifecycle.data} canStart={false} canRemark={can.remark(s.role)} onDone={load} />
              <Card title="Independent verification" subtitle="Checker step" icon={ShieldCheck} bodyClassName="p-4">
              <CheckerApprovalPanel r={r} original={original.data ?? r} history={history.data ?? []} me={s.username} onDone={load} /></Card></div> },
        ]} />
      ) : (
        <Workspace panels={[
          { key: "image", label: "Image", icon: ImageIcon, node: imagePanel, span: "col-span-5" },
          { key: "fields", label: "Fields", icon: ScanText, node: fieldsPanel, span: "col-span-4" },
          { key: "checks", label: "Findings", icon: ListChecks, node: findingsPanel, span: "col-span-3" },
        ]} />
      )}

      {awaitingReview && !can.review(s.role) && s.role !== "auditor" && (
        <InlineAlert tone="info" className="mt-5">This cheque is waiting for a receiver. You'll see the outcome here once it has been reviewed.</InlineAlert>
      )}

      <Card className="mt-5" title="Cheque lifecycle" subtitle="Stages that actually occurred — who was responsible and when" icon={RouteIcon}
        actions={lifecycle.data?.stages.length ? <Badge tone="neutral">{lifecycle.data.stages.length} stage{lifecycle.data.stages.length === 1 ? "" : "s"}</Badge> : undefined}>
        <ChequeLifecycle data={lifecycle.data} loading={lifecycle.loading} error={lifecycle.error} />
      </Card>

      <Card className="mt-5" title="Review history" subtitle="Receiver proposals and checker actions" icon={History}
        actions={history.data?.length ? <Badge tone="neutral">{history.data.length} entr{history.data.length === 1 ? "y" : "ies"}</Badge> : undefined}>
        {history.loading && !history.data ? <Skeleton className="h-20" /> : <ReviewHistory items={history.data ?? []} />}
      </Card>

      <ReplayDialog diff={diff} onClose={() => setDiff(null)} onInspect={(n) => { setDiff(null); setQuery({ run: String(n) }); }} />
    </PageContainer>
  );
}
