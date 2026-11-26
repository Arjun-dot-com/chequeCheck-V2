import { useCallback, useEffect, useState } from "react";
import { api, can, type ChequeResult, type ReviewEntry, type Role } from "../api";
import { ChecksList, DecisionBanner, FieldsTable } from "../components/ChequeParts";
import ImageOverlay from "../components/ImageOverlay";
import { CheckerPanel, ReviewForm } from "../components/ReviewForm";
import { Button, Card, ErrorBox, shortId } from "../components/ui";

export default function ChequePage({ id, role }: { id: string; role: Role }) {
  const [r, setR] = useState<ChequeResult | null>(null);
  const [run, setRun] = useState(0);
  const [history, setHistory] = useState<ReviewEntry[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => {
    api.cheque(id, run).then(setR).catch((e) => setErr(e.message));
    api.history(id).then(setHistory).catch(() => setHistory([]));
  }, [id, run]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {  // poll while still processing
    if (!r || r.decision || r.failed) return;
    const t = setTimeout(load, 1500);
    return () => clearTimeout(t);
  }, [r, load]);

  async function download() {
    try {
      const b = await api.report(id);
      const u = URL.createObjectURL(b);
      const a = Object.assign(document.createElement("a"), { href: u, download: `cheque_${id}.pdf` });
      a.click();
      URL.revokeObjectURL(u);
    } catch (e) { setErr((e as Error).message); }
  }

  if (!r) return err ? <ErrorBox error={err} /> : <div className="text-sm text-slate-500">Loading…</div>;
  const awaitingReview = r.decision?.outcome === "NEEDS_REVIEW" && ["DECIDED", "IN_REVIEW"].includes(r.stage) && !r.review.final_outcome;
  const awaitingCheck = r.stage === "REVIEWED" && r.review.checker_required && !r.review.final_outcome;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-lg font-semibold">Cheque <span className="font-mono">{shortId(r.id)}</span></h1>
        <span className="text-sm text-slate-500">{r.mode} · stage {r.stage} · received {r.created_at.replace("T", " ").slice(0, 19)}</span>
        {r.runs.length > 1 && (
          <label className="text-sm">View run
            <select className="ml-1 rounded border px-1" value={run} onChange={(e) => setRun(Number(e.target.value))}>
              {r.runs.map((x) => <option key={x} value={x}>{x === 0 ? "0 (system)" : x === r.review.review_run ? `${x} (human corrections)` : `${x} (re-run and compare, current models)`}</option>)}
            </select>
          </label>
        )}
        <span className="ml-auto"><Button kind="secondary" onClick={download}>Download report</Button></span>
      </div>
      <ErrorBox error={err} />
      <DecisionBanner r={r} />
      <div className="grid gap-4 lg:grid-cols-5">
        <div className="space-y-4 lg:col-span-3">
          <Card title="Cheque image" right={<span className="text-xs text-slate-500">green confident · amber uncertain · red not detected · dashed = template fallback</span>}>
            <ImageOverlay result={r} />
            <div className="mt-2 text-xs text-slate-500">Image sha256 {r.image.sha256} · {r.image.width}×{r.image.height}px</div>
          </Card>
          <FieldsTable r={r} />
        </div>
        <div className="space-y-4 lg:col-span-2"><ChecksList r={r} /></div>
      </div>
      {awaitingReview && can.review(role) && run === 0 && <ReviewForm r={r} onDone={load} />}
      {awaitingCheck && can.check(role) && <CheckerPanel r={r} history={history} onDone={load} />}
      {history.length > 0 && (
        <Card title="Review history">
          <ul className="space-y-1 text-sm">
            {history.map((h, i) => <li key={i}><span className="text-slate-500">{h.at.replace("T", " ").slice(0, 19)}</span> · <b>{h.by}</b> {h.action.replace("_", " ")}: {h.notes}</li>)}
          </ul>
        </Card>
      )}
    </div>
  );
}
