import { useEffect, useRef, useState } from "react";
import { motion } from "motion/react";
import { api } from "../api";
import { Button, Card, ErrorBox } from "../components/ui";
import { useToast } from "../ToastContext";
import { Upload, RotateCcw, RotateCw, CheckCircle2, Circle, Loader2, XCircle, FileImage } from "lucide-react";

const MAX_BYTES = 10 * 1024 * 1024;
const STAGES = [
  { key: "RECEIVED", label: "Received", desc: "Stored image & verified format" },
  { key: "QUALITY_OK", label: "Quality", desc: "Resolution & blur screening (IQ-01)" },
  { key: "PREPROCESSED", label: "Preprocess", desc: "Deskew & normalisation" },
  { key: "DETECTED", label: "Detect", desc: "Locate CTS-2010 field regions" },
  { key: "EXTRACTED", label: "Extract", desc: "Read handwriting, printed fields & optical MICR" },
  { key: "VALIDATED", label: "Validate", desc: "Run instrument, account & signature checks" },
  { key: "DECIDED", label: "Decide", desc: "Compute review decision & provenance" },
];

/** Rotate an image file by `deg` (multiples of 90) on a canvas; returns a new PNG file. */
async function rotated(file: File, deg: number): Promise<File> {
  if (deg % 360 === 0 || file.type === "application/pdf") return file;
  const bmp = await createImageBitmap(file);
  const swap = deg % 180 !== 0;
  const c = document.createElement("canvas");
  c.width = swap ? bmp.height : bmp.width;
  c.height = swap ? bmp.width : bmp.height;
  const ctx = c.getContext("2d")!;
  ctx.translate(c.width / 2, c.height / 2);
  ctx.rotate((deg * Math.PI) / 180);
  ctx.drawImage(bmp, -bmp.width / 2, -bmp.height / 2);
  const blob = await new Promise<Blob>((res) => c.toBlob((b) => res(b!), "image/png"));
  return new File([blob], file.name.replace(/\.\w+$/, "") + ".png", { type: "image/png" });
}

function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export default function UploadPage() {
  const [mode, setMode] = useState<"presenting" | "paying">("presenting");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [rot, setRot] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [stages, setStages] = useState<string[]>([]);
  const [id, setId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const es = useRef<EventSource | null>(null);
  const { toast } = useToast();

  useEffect(() => () => { es.current?.close(); if (preview) URL.revokeObjectURL(preview); }, [preview]);

  function pick(f: File | undefined) {
    setErr(null); setStages([]); setId(null); setRot(0);
    if (!f) return;
    if (f.size > MAX_BYTES) {
      setFile(null);
      const msg = "File is larger than 10 MB";
      setErr(msg);
      toast("error", msg);
      return;
    }
    if (!/\.(png|jpe?g|pdf)$/i.test(f.name)) {
      setFile(null);
      const msg = "Use a PNG, JPEG or PDF file";
      setErr(msg);
      toast("error", msg);
      return;
    }
    setFile(f);
    setPreview(f.type === "application/pdf" ? null : URL.createObjectURL(f));
  }

  function handleDrop(e: React.DragEvent) {
    e.preventDefault(); setDragOver(false);
    const f = e.dataTransfer.files[0];
    if (f) pick(f);
  }

  async function upload() {
    if (!file) return;
    setErr(null); setStages([]); setBusy(true);
    try {
      const f = await rotated(file, rot);
      if (f.size > MAX_BYTES) {
        setErr("Rotated file is larger than 10 MB");
        setBusy(false);
        return;
      }
      const { id: cid, events_token } = await api.upload(f, mode);
      setId(cid);
      setStages(["RECEIVED"]);
      toast("info", "Cheque uploaded — running validation pipeline");
      es.current?.close();
      const src = new EventSource(`/cheques/${cid}/events?token=${encodeURIComponent(events_token)}`);
      es.current = src;
      src.addEventListener("stage", (e) => {
        const stageName = JSON.parse((e as MessageEvent).data).stage as string;
        setStages((s) => (s.includes(stageName) ? s : [...s, stageName]));
      });
      src.addEventListener("done", () => {
        src.close();
        setBusy(false);
        toast("success", "Processing complete");
        setTimeout(() => { location.hash = `#/cheque/${cid}`; }, 250);
      });
      src.onerror = () => {
        src.close();
        setBusy(false);
      };
    } catch (e) {
      const msg = (e as Error).message;
      setErr(msg);
      toast("error", msg);
      setBusy(false);
    }
  }

  const currentStageIdx = STAGES.findIndex((s) => !stages.includes(s.key));
  const failed = stages.includes("FAILED");
  const progressPct = failed ? 100 : Math.round((STAGES.filter((s) => stages.includes(s.key)).length / STAGES.length) * 100);

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      {/* Upload card */}
      <Card title="Upload a cheque image">
        <div className="space-y-5">
          {/* Mode selector — segmented control */}
          <div>
            <span className="block text-sm font-medium text-foreground mb-2">Processing mode</span>
            <div className="flex rounded-[var(--radius-md)] border border-border bg-surface-sunken p-0.5" role="radiogroup" aria-label="Processing mode">
              {(["presenting", "paying"] as const).map((m) => (
                <button key={m} type="button" role="radio" aria-checked={mode === m} onClick={() => setMode(m)}
                  className={`flex-1 rounded-[var(--radius-sm)] px-4 py-2 text-sm font-medium transition-colors focus-ring cursor-pointer
                    ${mode === m ? "bg-surface-raised text-foreground shadow-sm" : "text-foreground-muted hover:text-foreground"}`}>
                  {m === "presenting" ? "Presenting bank" : "Paying bank"}
                </button>
              ))}
            </div>
            <p className="mt-1.5 text-xs text-foreground-muted">
              {mode === "presenting"
                ? "Presenting bank: checks image quality, extracted fields, date rules, and IFSC lookup before clearing."
                : "Paying bank: additionally checks account status, stop-payment, cheque book range, positive pay, and signature similarity."}
            </p>
          </div>

          {/* Drop zone */}
          <div
            onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
            onDragLeave={() => setDragOver(false)}
            onDrop={handleDrop}
            className={`relative flex flex-col items-center justify-center gap-3 rounded-[var(--radius-lg)] border-2 border-dashed p-8 transition-colors cursor-pointer
              ${dragOver ? "border-brand-500 bg-brand-50 dark:bg-brand-950/50" : "border-border hover:border-brand-400 hover:bg-surface-sunken"}`}>
            <FileImage className="h-10 w-10 text-foreground-subtle" aria-hidden />
            <div className="text-center">
              <p className="text-sm font-medium text-foreground">Drop a cheque image here, or click to browse</p>
              <p className="mt-1 text-xs text-foreground-muted">PNG, JPEG or PDF (page 1 only) · Max 10 MB</p>
            </div>
            <input type="file" accept=".png,.jpg,.jpeg,.pdf" aria-label="Choose cheque file"
              onChange={(e) => pick(e.target.files?.[0])}
              className="absolute inset-0 w-full h-full opacity-0 cursor-pointer" />
          </div>

          {/* File info */}
          {file && (
            <div className="flex items-center gap-3 rounded-[var(--radius-md)] border border-border bg-surface-sunken px-3 py-2">
              <FileImage className="h-4 w-4 text-foreground-muted shrink-0" aria-hidden />
              <span className="text-sm text-foreground truncate flex-1">{file.name}</span>
              <span className="text-xs font-tabular text-foreground-muted">{formatSize(file.size)}</span>
            </div>
          )}

          {/* Rotate + upload buttons */}
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="secondary" size="sm" disabled={!preview || busy} onClick={() => setRot((r) => (r + 270) % 360)}>
              <RotateCcw className="h-4 w-4" /> Rotate left
            </Button>
            <Button variant="secondary" size="sm" disabled={!preview || busy} onClick={() => setRot((r) => (r + 90) % 360)}>
              <RotateCw className="h-4 w-4" /> Rotate right
            </Button>
            <Button disabled={!file || busy || !!id} onClick={upload} className="ml-auto">
              <Upload className="h-4 w-4" /> {busy ? "Uploading…" : "Upload & process"}
            </Button>
          </div>

          <ErrorBox error={err} />
        </div>
      </Card>

      {/* Preview & progress */}
      <div className="space-y-6">
        <Card title="Preview">
          {preview ? (
            <div className="flex items-center justify-center overflow-hidden rounded-[var(--radius-md)] bg-surface-sunken min-h-[220px] max-h-[320px] p-2">
              <img src={preview} alt="Cheque preview" className="max-h-[300px] max-w-full object-contain transition-transform duration-200"
                style={{ transform: `rotate(${rot}deg)` }} />
            </div>
          ) : (
            <div className="flex items-center justify-center rounded-[var(--radius-md)] bg-surface-sunken min-h-[220px] text-sm text-foreground-muted">
              {file ? `${file.name} (PDF preview unavailable — page 1 will be processed)` : "No file selected"}
            </div>
          )}
        </Card>

        {/* Animated Stage Stepper */}
        {id && (
          <Card title="Pipeline progress" right={<span className="text-xs font-tabular text-foreground-muted">{progressPct}%</span>}>
            <div className="mb-4 h-1.5 w-full overflow-hidden rounded-full bg-surface-sunken">
              <motion.div
                className={`h-full rounded-full ${failed ? "bg-[var(--color-outcome-fail-verified)]" : "bg-brand-600 dark:bg-brand-400"}`}
                initial={{ width: 0 }}
                animate={{ width: `${progressPct}%` }}
                transition={{ duration: 0.18 }}
              />
            </div>

            <ol className="space-y-2.5">
              {STAGES.map((s, i) => {
                const done = stages.includes(s.key);
                const isCurrent = i === currentStageIdx && !failed;
                let Icon = Circle;
                let color = "text-foreground-subtle";
                if (done) { Icon = CheckCircle2; color = "text-[var(--color-state-confident)]"; }
                else if (isCurrent) { Icon = Loader2; color = "text-brand-600 dark:text-brand-400"; }

                return (
                  <motion.li key={s.key}
                    initial={{ opacity: 0.6, x: -4 }}
                    animate={{ opacity: done || isCurrent ? 1 : 0.65, x: 0 }}
                    transition={{ duration: 0.16 }}
                    className={`flex items-center gap-3 rounded-[var(--radius-md)] px-3 py-2 border transition-colors
                      ${isCurrent ? "border-brand-500/40 bg-brand-50/40 dark:bg-brand-950/40" : "border-transparent"}`}>
                    <div className={`shrink-0 ${color}`}>
                      <Icon className={`h-4 w-4 ${isCurrent ? "animate-spin" : ""}`} aria-hidden />
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className={`text-sm ${done || isCurrent ? "text-foreground font-medium" : "text-foreground-muted"}`}>{s.label}</div>
                      <div className="text-xs text-foreground-subtle truncate">{s.desc}</div>
                    </div>
                    {done && (
                      <span className="text-[10px] font-semibold text-[var(--color-state-confident-text)] bg-[var(--color-state-confident-bg)] rounded-full px-2 py-0.5 uppercase tracking-wider">
                        Done
                      </span>
                    )}
                  </motion.li>
                );
              })}
              {failed && (
                <li className="flex items-center gap-3 px-3 py-2 text-[var(--color-outcome-fail-verified-text)] bg-[var(--color-outcome-fail-verified-bg)] rounded-[var(--radius-md)]">
                  <XCircle className="h-4 w-4 shrink-0" aria-hidden />
                  <span className="text-sm font-medium">Processing failed</span>
                </li>
              )}
            </ol>
          </Card>
        )}
      </div>
    </div>
  );
}
