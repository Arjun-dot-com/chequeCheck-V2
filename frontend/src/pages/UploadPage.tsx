import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { Button, Card, ErrorBox } from "../components/ui";

const MAX_BYTES = 10 * 1024 * 1024;
const STAGES = ["RECEIVED", "QUALITY_OK", "PREPROCESSED", "DETECTED", "EXTRACTED", "VALIDATED", "DECIDED"];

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

export default function UploadPage() {
  const [mode, setMode] = useState<"presenting" | "paying">("presenting");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [rot, setRot] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [stages, setStages] = useState<string[]>([]);
  const [id, setId] = useState<string | null>(null);
  const es = useRef<EventSource | null>(null);

  useEffect(() => () => { es.current?.close(); if (preview) URL.revokeObjectURL(preview); }, [preview]);

  function pick(f: File | undefined) {
    setErr(null); setStages([]); setId(null); setRot(0);
    if (!f) return;
    if (f.size > MAX_BYTES) { setFile(null); setErr("File is larger than 10 MB"); return; }
    if (!/\.(png|jpe?g|pdf)$/i.test(f.name)) { setFile(null); setErr("Use a PNG, JPEG or PDF file"); return; }
    setFile(f);
    setPreview(f.type === "application/pdf" ? null : URL.createObjectURL(f));
  }

  async function upload() {
    if (!file) return;
    setErr(null); setStages([]);
    try {
      const f = await rotated(file, rot);
      if (f.size > MAX_BYTES) { setErr("Rotated file is larger than 10 MB"); return; }
      const { id, events_token } = await api.upload(f, mode);
      setId(id);
      es.current?.close();
      const src = new EventSource(`/cheques/${id}/events?token=${encodeURIComponent(events_token)}`);
      es.current = src;
      src.addEventListener("stage", (e) => setStages((s) => [...s, JSON.parse((e as MessageEvent).data).stage]));
      src.addEventListener("done", () => { src.close(); location.hash = `#/cheque/${id}`; });
      src.onerror = () => src.close();
    } catch (e) { setErr((e as Error).message); }
  }

  return (
    <div className="grid gap-4 md:grid-cols-2">
      <Card title="Upload a cheque">
        <div className="space-y-3">
          <div className="flex gap-4 text-sm">
            {(["presenting", "paying"] as const).map((m) => (
              <label key={m} className="flex items-center gap-1">
                <input type="radio" checked={mode === m} onChange={() => setMode(m)} />{m === "presenting" ? "Presenting bank" : "Paying bank"}
              </label>
            ))}
          </div>
          <input type="file" accept=".png,.jpg,.jpeg,.pdf" onChange={(e) => pick(e.target.files?.[0])} className="text-sm" />
          <div className="flex gap-2">
            <Button kind="secondary" disabled={!preview} onClick={() => setRot((r) => (r + 270) % 360)}>⟲ Rotate</Button>
            <Button kind="secondary" disabled={!preview} onClick={() => setRot((r) => (r + 90) % 360)}>⟳ Rotate</Button>
            <Button disabled={!file} onClick={upload}>Upload</Button>
          </div>
          <ErrorBox error={err} />
          <p className="text-xs text-slate-500">Max 10 MB. PDFs: only the first page is processed.</p>
        </div>
      </Card>
      <Card title="Preview & progress">
        {preview ? (
          <div className="flex h-64 items-center justify-center overflow-hidden rounded bg-slate-100">
            <img src={preview} alt="preview" className="max-h-64 max-w-full transition-transform" style={{ transform: `rotate(${rot}deg)` }} />
          </div>
        ) : <div className="text-sm text-slate-500">{file ? file.name : "No file selected"}</div>}
        {id && (
          <ol className="mt-3 space-y-1 text-sm">
            {STAGES.map((s) => (
              <li key={s} className={stages.includes(s) ? "text-emerald-700" : "text-slate-400"}>{stages.includes(s) ? "✓" : "○"} {s}</li>
            ))}
            {stages.includes("FAILED") && <li className="text-rose-700">Processing failed</li>}
          </ol>
        )}
      </Card>
    </div>
  );
}
