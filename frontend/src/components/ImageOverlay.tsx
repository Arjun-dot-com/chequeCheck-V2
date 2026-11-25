import { useEffect, useState } from "react";
import { api, type ChequeResult } from "../api";
import { FIELD_LABEL, STATE_STYLE, fieldValue } from "../format";

/** Cheque image with absolutely positioned boxes (percent of the original image size), coloured by field state. */
export default function ImageOverlay({ result }: { result: ChequeResult }) {
  const [url, setUrl] = useState<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  useEffect(() => {
    let u: string | null = null;
    api.image(result.id).then((b) => { u = URL.createObjectURL(b); setUrl(u); }).catch(() => setUrl(null));
    return () => { if (u) URL.revokeObjectURL(u); };
  }, [result.id]);
  const { width: W, height: H } = result.image;
  return (
    <div className="relative w-full select-none" style={{ aspectRatio: `${W} / ${H}` }}>
      {url ? <img src={url} alt="cheque" className="absolute inset-0 h-full w-full rounded" /> : <div className="absolute inset-0 animate-pulse rounded bg-slate-100" />}
      {Object.entries(result.fields).map(([name, f]) => {
        if (!f.box) return null;
        const [x1, y1, x2, y2] = f.box;
        const st = STATE_STYLE[f.state];
        const dashed = f.source === "template_fallback" ? "border-dashed" : "border-solid";
        return (
          <div key={name} onMouseEnter={() => setHover(name)} onMouseLeave={() => setHover(null)}
            className={`absolute border-2 ${st.border} ${dashed} hover:bg-white/20`}
            style={{ left: `${(x1 / W) * 100}%`, top: `${(y1 / H) * 100}%`, width: `${((x2 - x1) / W) * 100}%`, height: `${((y2 - y1) / H) * 100}%` }}>
            {hover === name && (
              <div className="absolute left-0 top-full z-20 mt-1 w-80 rounded border border-slate-200 bg-white p-3 text-xs shadow-lg">
                <div className="mb-1 font-semibold">{FIELD_LABEL[name] ?? name} <span className={`ml-1 rounded px-1 ${st.badge}`}>{st.label}</span></div>
                <div>Value: <span className="font-mono">{fieldValue(name, f.value)}</span></div>
                <div>Confidence: {f.confidence === null ? "—" : f.confidence.toFixed(3)} · calibration: {f.calibration}</div>
                {f.source === "template_fallback" && <div className="text-amber-700">Region from template fallback (lower trust)</div>}
                {f.candidates.length > 0 && (
                  <div className="mt-1">Top candidates:
                    <ol className="ml-4 list-decimal">
                      {f.candidates.slice(0, 3).map((c, i) => (
                        <li key={i} className="font-mono">{c.text || "∅"} <span className="text-slate-500">({c.score === null ? "—" : c.score.toFixed(3)})</span></li>
                      ))}
                    </ol>
                  </div>
                )}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
