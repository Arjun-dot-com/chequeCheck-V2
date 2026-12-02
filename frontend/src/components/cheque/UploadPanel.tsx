import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  ArrowRight, CheckCircle2, CloudUpload, FileText, Landmark, Lock, RotateCcw, RotateCw, Send, Trash2, Upload, XCircle,
} from "lucide-react";
import { newIdempotencyKey, uploadWithProgress } from "../../api";
import { formatBytes, shortId, TERMINAL_STAGES } from "../../format";
import { useChequeEvents } from "../../hooks/useChequeEvents";
import { navigate } from "../../lib/router";
import { useToast } from "../../context/ToastContext";
import { Button } from "../common/Button";
import { CopyButton, InlineAlert, Segmented } from "../common/primitives";
import { ProcessingTimeline } from "./ProcessingTimeline";

const MAX_BYTES = 10 * 1024 * 1024;
const OK_EXT = /\.(png|jpe?g|pdf)$/i;
type Mode = "presenting" | "paying";

/** Rotates an image by a multiple of 90° on a canvas (PDFs are sent unchanged). */
async function rotated(file: File, deg: number): Promise<File> {
  if (deg % 360 === 0 || file.type === "application/pdf") return file;
  const bmp = await createImageBitmap(file);
  const swap = deg % 180 !== 0;
  const c = document.createElement("canvas");
  c.width = swap ? bmp.height : bmp.width; c.height = swap ? bmp.width : bmp.height;
  const ctx = c.getContext("2d")!;
  ctx.translate(c.width / 2, c.height / 2); ctx.rotate((deg * Math.PI) / 180); ctx.drawImage(bmp, -bmp.width / 2, -bmp.height / 2);
  const blob = await new Promise<Blob>((res) => c.toBlob((b) => res(b!), "image/png"));
  return new File([blob], file.name.replace(/\.\w+$/, "") + ".png", { type: "image/png" });
}

/**
 * Upload → processing (live SSE) → completion. Never navigates on its own: the user chooses when to open results.
 * Modes are exactly the two the backend accepts (POST /cheques `mode`).
 */
export function UploadPanel({ compact = false }: { compact?: boolean }) {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [rot, setRot] = useState(0);
  const [mode, setMode] = useState<Mode>("presenting");
  const [fmt, setFmt] = useState<"auto" | "cts2010_synthetic" | "idrbt">("auto");
  const [over, setOver] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [sub, setSub] = useState<{ id: string; token: string } | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const [waking, setWaking] = useState<string | null>(null);  // cold-start retry notice
  const idemKey = useRef<string | null>(null);  // one key per selected file; reused by every retry of its upload
  const { toast } = useToast();
  const { events, status, finalStage } = useChequeEvents(sub?.id ?? null, { initialToken: sub?.token, enabled: !!sub });

  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview); }, [preview]);
  const lastStage = events.filter((e) => !e.run).at(-1)?.stage;
  const finished = finalStage ?? (lastStage && TERMINAL_STAGES.includes(lastStage) ? lastStage : null);
  const failed = finished === "FAILED";

  useEffect(() => {
    if (!finished) return;
    if (failed) toast("error", "Processing failed", "The pipeline could not finish this cheque. Try another image.");
    else toast("success", "Validation complete", "Results are ready to view.");
  }, [finished, failed, toast]);

  function pick(f: File | undefined | null) {
    setErr(null);
    if (!f) return;
    if (!OK_EXT.test(f.name)) { setErr(`"${f.name}" is not supported. Use PNG, JPG/JPEG or PDF.`); return; }
    if (f.size > MAX_BYTES) { setErr(`"${f.name}" is ${formatBytes(f.size)} — the limit is 10 MB.`); return; }
    if (preview) URL.revokeObjectURL(preview);
    setFile(f); setRot(0); idemKey.current = newIdempotencyKey();
    setPreview(f.type === "application/pdf" || /\.pdf$/i.test(f.name) ? null : URL.createObjectURL(f));
  }
  function reset() {
    if (preview) URL.revokeObjectURL(preview);
    setFile(null); setPreview(null); setRot(0); setErr(null); setProgress(null); setSub(null);
    if (input.current) input.current.value = "";
  }

  async function submit() {
    if (!file || progress !== null) return;
    setErr(null); setProgress(0); setWaking(null);
    try {
      const f = await rotated(file, rot);
      if (f.size > MAX_BYTES) throw new Error("After rotation the file exceeds 10 MB. Upload it unrotated instead.");
      const res = await uploadWithProgress(f, mode, setProgress, fmt, {
        idempotencyKey: idemKey.current ?? (idemKey.current = newIdempotencyKey()),
        onRetry: (n, wait) => setWaking(`The server is starting up — retrying (attempt ${n + 1}) in ${Math.round(wait / 1000)} s. Your cheque will only be submitted once.`),
      });
      setWaking(null);
      setSub({ id: res.id, token: res.events_token });
      toast("info", res.duplicate ? "Cheque already received" : "Cheque received",
        `Reference ${shortId(res.id)} — ${res.duplicate ? "this upload had already reached the server; no duplicate was created." : "validation has started."}`);
    } catch (e) {
      setWaking(null);
      setProgress(null);
      setErr((e as Error).message);
      toast("error", "Upload failed", (e as Error).message);
    }
  }

  /* ── Stage 2/3: processing & completion ─────────────────────────── */
  if (sub) {
    return (
      <div className="card overflow-hidden">
        <div className="flex flex-wrap items-center gap-3 border-b border-line-soft px-5 py-4">
          <span className={`flex h-10 w-10 items-center justify-center rounded-[10px] ${failed ? "bg-danger-bg text-danger" : finished ? "bg-success-bg text-success" : "bg-info-bg text-info"}`}>
            {failed ? <XCircle className="h-5 w-5" /> : finished ? <CheckCircle2 className="h-5 w-5" /> : <CloudUpload className="h-5 w-5" />}
          </span>
          <div className="min-w-0 flex-1">
            <p className="font-semibold text-fg">{failed ? "Processing failed" : finished ? "Cheque processed" : "Validating cheque…"}</p>
            <p className="flex items-center gap-1 text-sm text-fg-muted">Reference <span className="font-mono font-medium text-fg">{sub.id}</span><CopyButton value={sub.id} label="Copy cheque ID" /></p>
          </div>
        </div>
        <div className="p-5">
          <ProcessingTimeline events={events} status={status} compact={compact} />
          {status === "error" && !finished && (
            <InlineAlert tone="warning" className="mt-4" title="Live updates stopped">
              The cheque was received and is still being processed on the server. Open it to see its current state.
            </InlineAlert>
          )}
          <div className="mt-5 flex flex-wrap justify-end gap-2">
            <Button variant="secondary" icon={Upload} onClick={reset}>Upload another</Button>
            <Button icon={ArrowRight} onClick={() => navigate(`/cheque/${sub.id}`)} variant={finished ? "primary" : "secondary"}>
              {finished ? "View results" : "Open cheque"}
            </Button>
          </div>
        </div>
      </div>
    );
  }

  /* ── Stage 1: select & submit ─────────────────────────────────── */
  const uploading = progress !== null;
  return (
    <div className="card overflow-hidden">
      <div className="p-5 sm:p-6">
        <AnimatePresence mode="wait" initial={false}>
          {!file ? (
            <motion.div key="drop" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
              onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragEnter={(e) => { e.preventDefault(); setOver(true); }}
              onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setOver(false); }}
              onDrop={(e) => { e.preventDefault(); setOver(false); pick(e.dataTransfer.files[0]); }}
              className={`dropzone ${over ? "is-over bg-accent-soft" : "bg-sunken/40"} relative flex flex-col items-center justify-center rounded-[14px] px-6 text-center transition-colors duration-200 ${compact ? "py-10" : "py-14"}`}>
              <motion.div animate={over ? { y: -6, scale: 1.08 } : { y: 0, scale: 1 }} transition={{ type: "spring", stiffness: 380, damping: 20 }}
                className="mb-4 flex h-14 w-14 items-center justify-center rounded-[14px] border border-line bg-surface text-accent-text shadow-[var(--shadow-card)]">
                <CloudUpload className="h-7 w-7" aria-hidden />
              </motion.div>
              <p className="text-lg font-semibold text-fg">{over ? "Release to upload" : "Drop your cheque here"}</p>
              <p className="mt-1 text-sm text-fg-muted">PNG, JPG, JPEG or PDF (first page) · up to 10 MB</p>
              <Button variant="secondary" className="mt-5" icon={FileText} onClick={() => input.current?.click()}>Or browse files</Button>
              <input ref={input} type="file" accept=".png,.jpg,.jpeg,.pdf,image/png,image/jpeg,application/pdf" className="sr-only"
                aria-label="Choose a cheque file" onChange={(e) => pick(e.target.files?.[0])} />
            </motion.div>
          ) : (
            <motion.div key="file" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="grid gap-5 md:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
              <div className="flex min-h-[200px] items-center justify-center overflow-hidden rounded-[12px] border border-line bg-sunken p-3">
                {preview ? (
                  <img src={preview} alt="Selected cheque preview" className="max-h-[260px] max-w-full object-contain transition-transform duration-300" style={{ transform: `rotate(${rot}deg)` }} />
                ) : (
                  <div className="text-center text-sm text-fg-muted"><FileText className="mx-auto mb-2 h-8 w-8" />PDF selected — page 1 will be processed</div>
                )}
              </div>
              <div className="flex flex-col gap-4">
                <div className="flex items-start gap-3 rounded-[10px] border border-line bg-surface p-3">
                  <FileText className="mt-0.5 h-5 w-5 shrink-0 text-fg-muted" aria-hidden />
                  <div className="min-w-0 flex-1"><p className="truncate text-sm font-medium text-fg">{file.name}</p><p className="tabular text-xs text-fg-muted">{formatBytes(file.size)}</p></div>
                  <Button size="sm" variant="ghost" icon={Trash2} onClick={reset} disabled={uploading} aria-label="Remove file">Remove</Button>
                </div>
                {preview && (
                  <div className="flex gap-2">
                    <Button size="sm" variant="secondary" icon={RotateCcw} onClick={() => setRot((r) => (r + 270) % 360)} disabled={uploading}>Rotate left</Button>
                    <Button size="sm" variant="secondary" icon={RotateCw} onClick={() => setRot((r) => (r + 90) % 360)} disabled={uploading}>Rotate right</Button>
                  </div>
                )}
                <div>
                  <p className="mb-1.5 text-[13px] font-medium text-fg">Processing mode</p>
                  <Segmented label="Processing mode" value={mode} onChange={setMode}
                    options={[{ value: "presenting", label: "Presenting bank", icon: Send }, { value: "paying", label: "Paying bank", icon: Landmark }]} />
                  <p className="mt-1.5 text-xs text-fg-muted">
                    {mode === "presenting" ? "Image quality, extraction consistency, date and IFSC checks before clearing."
                      : "Adds account status, cheque-leaf issue, stop payment, funds, Positive Pay, duplicate and signature-similarity checks."}
                  </p>
                </div>
                <div>
                  <p className="mb-1.5 text-[13px] font-medium text-fg">Cheque format</p>
                  <Segmented label="Cheque format" size="sm" value={fmt} onChange={setFmt}
                    options={[{ value: "auto", label: "Auto-detect" }, { value: "cts2010_synthetic", label: "CTS-2010" }, { value: "idrbt", label: "IDRBT" }]} />
                  <p className="mt-1.5 text-xs text-fg-muted">
                    {fmt === "auto" ? "Identified from the printed layout. If no known layout matches, the cheque is marked Unknown and sent for review."
                      : "Your choice is recorded under your name. The automatic result is kept, and a contradiction sends the cheque for review."}
                  </p>
                </div>
                {uploading && (
                  <div aria-live="polite">
                    <div className="mb-1 flex justify-between text-xs text-fg-muted"><span>{progress! < 1 ? "Uploading…" : "Upload complete — registering cheque…"}</span><span className="tabular">{Math.round(progress! * 100)}%</span></div>
                    <div className="h-1.5 overflow-hidden rounded-full bg-sunken"><motion.div className="h-full bg-accent" animate={{ width: `${progress! * 100}%` }} /></div>
                  </div>
                )}
                <Button size="lg" icon={Upload} onClick={submit} loading={uploading} loadingText="Uploading…" className="mt-auto">Submit for validation</Button>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
        {waking && <InlineAlert tone="info" className="mt-4" title="Waiting for the server">{waking}</InlineAlert>}
        {err && <InlineAlert tone="danger" className="mt-4" title="File not accepted">{err}</InlineAlert>}
      </div>
      <div className="flex items-center gap-2 border-t border-line-soft bg-sunken/40 px-5 py-3 text-xs text-fg-muted">
        <Lock className="h-3.5 w-3.5 shrink-0" aria-hidden />
        Images are sent only to this ChequeCheck server over your signed-in session and stored by content hash for audit. Use demonstration cheques only.
      </div>
    </div>
  );
}
