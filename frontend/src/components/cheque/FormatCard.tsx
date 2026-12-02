import { useState } from "react";
import { FileQuestion, Layers, UserPen } from "lucide-react";
import { api, type FormatInfo } from "../../api";
import { FORMAT_LABEL, FORMAT_STATUS_LABEL } from "../../format";
import { useToast } from "../../context/ToastContext";
import { Badge, InlineAlert, SelectInput, TextArea, Tooltip } from "../common/primitives";
import { Button } from "../common/Button";
import { Modal } from "../common/overlays";

/** Phase 8: set the format by hand when identification is uncertain. The server records who did it and why, keeps the
 *  automatic result, and re-processes the cheque as a new run (the original run is never changed). */
function FormatOverride({ chequeId, current, urgent, onDone }: { chequeId: string; current: string | null; urgent: boolean; onDone: () => void }) {
  const { toast } = useToast();
  const [open, setOpen] = useState(false);
  const [fmt, setFmt] = useState(current === "idrbt" ? "cts2010_synthetic" : "idrbt");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function go() {
    setBusy(true); setErr(null);
    try {
      const r = await api.overrideFormat(chequeId, fmt, reason.trim());
      toast("success", "Format set and cheque re-processed", `Run ${r.run}: ${r.decision} (${r.deciding_rule})`);
      setOpen(false); setReason(""); onDone();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <>
      <Button size="sm" className="mt-2.5" variant={urgent ? "primary" : "secondary"} icon={UserPen} onClick={() => setOpen(true)}>
        {urgent ? "Select format manually" : "Change format"}</Button>
      <Modal open={open} onClose={() => setOpen(false)} title="Select the cheque format" icon={Layers}
        description="Your choice, your name and the reason are recorded. The automatic result is kept, and the cheque is re-processed with the chosen format's layout as a new run."
        footer={<><Button variant="secondary" onClick={() => setOpen(false)}>Cancel</Button><Button onClick={go} loading={busy} loadingText="Re-processing…" disabled={reason.trim().length < 3}>Set format</Button></>}>
        <div className="space-y-3">
          <SelectInput label="Format" value={fmt} onChange={(e) => setFmt(e.target.value)}>
            <option value="cts2010_synthetic">{FORMAT_LABEL.cts2010_synthetic}</option>
            <option value="idrbt">{FORMAT_LABEL.idrbt}</option>
          </SelectInput>
          <TextArea label="Reason" required rows={2} hint="e.g. 'Axis Bank leaf; header too faded for automatic matching'" value={reason} onChange={(e) => setReason(e.target.value)} />
          {err && <InlineAlert tone="danger">{err}</InlineAlert>}
        </div>
      </Modal>
    </>
  );
}

/** Phase 3: the cheque's layout format and the evidence behind it. Similarity and margin are measurements compared with
 *  thresholds chosen on a dev split - not probabilities. */
export function FormatCard({ info, override }: { info: FormatInfo | null | undefined; override?: { chequeId: string; onDone: () => void } }) {
  if (!info) {
    return (
      <div className="rounded-[10px] border border-line bg-surface p-3.5 text-sm">
        <p className="flex items-center gap-1.5 text-[13px] font-semibold text-fg"><Layers className="h-4 w-4 text-fg-muted" />Cheque format</p>
        <p className="mt-1 text-xs text-fg-muted">Not recorded: this cheque was processed before format identification existed.</p>
        {override && <FormatOverride chequeId={override.chequeId} current={null} urgent onDone={override.onDone} />}
      </div>
    );
  }
  const tone = info.format === "unknown" ? "warning" : info.selection === "manual" ? "info" : "success";
  const uncertain = info.status === "unknown" || info.status === "unavailable";
  return (
    <div className="rounded-[10px] border border-line bg-surface p-3.5 text-sm">
      <div className="flex items-center justify-between gap-2">
        <p className="flex items-center gap-1.5 text-[13px] font-semibold text-fg"><Layers className="h-4 w-4 text-fg-muted" />Cheque format</p>
        <Badge tone={tone} icon={info.format === "unknown" ? FileQuestion : info.selection === "manual" ? UserPen : undefined}>
          {FORMAT_LABEL[info.format] ?? info.format}
        </Badge>
      </div>
      <p className="mt-1 text-xs text-fg-muted">
        {FORMAT_STATUS_LABEL[info.status] ?? info.status}
        {info.layout && info.status !== "manual" ? <> · nearest layout <span className="font-mono">{info.layout}</span></> : null}
      </p>
      {info.similarity !== null && (
        <Tooltip content="Similarity of the printed header to the nearest reference leaf, and its margin over the other format. Measurements compared with thresholds, not probabilities.">
          <p className="tabular mt-1.5 text-xs text-fg">
            similarity {info.similarity.toFixed(3)} (≥ {info.thresholds.min_similarity}) · margin {info.margin?.toFixed(3)} (≥ {info.thresholds.min_margin})
          </p>
        </Tooltip>
      )}
      {info.selection === "manual" && info.automatic_prediction && (
        <p className="mt-1.5 text-xs text-fg-muted">
          Automatic result kept: {FORMAT_LABEL[info.automatic_prediction.format] ?? info.automatic_prediction.format}
          {" "}({FORMAT_STATUS_LABEL[info.automatic_prediction.status] ?? info.automatic_prediction.status})
        </p>
      )}
      {info.reasons.length > 0 && <p className="mt-1.5 text-xs text-fg-muted">{info.reasons[0]}</p>}
      {info.index_version && <p className="mt-1 font-mono text-[11px] text-fg-subtle">{info.index_version}</p>}
      {uncertain && <p className="mt-1.5 text-xs font-medium text-warning">Identification is uncertain: this cheque cannot be approved automatically.</p>}
      {override && <FormatOverride chequeId={override.chequeId} current={info.format} urgent={uncertain} onDone={override.onDone} />}
    </div>
  );
}
