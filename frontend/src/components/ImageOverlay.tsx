import { useEffect, useRef, useState } from "react";
import { api, type ChequeResult, type FieldState } from "../api";
import { FIELD_LABEL, STATE_STYLE, fieldValue } from "../format";
import { StateBadge } from "./ui";
import { ZoomIn, ZoomOut, Maximize2, Eye, EyeOff } from "lucide-react";

const ZOOM_STEP = 0.25;
const MIN_ZOOM = 0.5;
const MAX_ZOOM = 4;

/** Cheque image with zoom, pan and absolutely positioned overlay boxes. */
export default function ImageOverlay({ result, highlightField, onFieldHover, onFieldClick, imageUrl }: {
  result: ChequeResult;
  highlightField?: string | null;
  onFieldHover?: (name: string | null) => void;
  onFieldClick?: (name: string) => void;
  imageUrl?: string | null;
}) {
  const [internalUrl, setInternalUrl] = useState<string | null>(null);
  const url = imageUrl !== undefined ? imageUrl : internalUrl;
  const [hover, setHover] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [dragging, setDragging] = useState(false);
  const [visibleStates, setVisibleStates] = useState<Set<FieldState>>(new Set(["confident", "uncertain", "not_detected", "unsupported"]));
  const lastMouse = useRef({ x: 0, y: 0 });
  const dragDist = useRef(0);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (imageUrl !== undefined) return;
    let u: string | null = null;
    api.image(result.id).then((b) => { u = URL.createObjectURL(b); setInternalUrl(u); }).catch(() => setInternalUrl(null));
    return () => { if (u) URL.revokeObjectURL(u); };
  }, [result.id, imageUrl]);

  const { width: W, height: H } = result.image;

  function handleWheel(e: React.WheelEvent) {
    e.preventDefault();
    setZoom((z) => Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, z + (e.deltaY > 0 ? -ZOOM_STEP : ZOOM_STEP))));
  }

  function handleMouseDown(e: React.MouseEvent) {
    if (e.button !== 0) return;
    setDragging(true);
    dragDist.current = 0;
    lastMouse.current = { x: e.clientX, y: e.clientY };
  }

  function handleMouseMove(e: React.MouseEvent) {
    if (!dragging) return;
    const dx = e.clientX - lastMouse.current.x;
    const dy = e.clientY - lastMouse.current.y;
    dragDist.current += Math.abs(dx) + Math.abs(dy);
    setPan((p) => ({ x: p.x + dx, y: p.y + dy }));
    lastMouse.current = { x: e.clientX, y: e.clientY };
  }

  function fitToWidth() { setZoom(1); setPan({ x: 0, y: 0 }); }

  function toggleState(s: FieldState) {
    setVisibleStates((set) => {
      const next = new Set(set);
      if (next.has(s)) next.delete(s); else next.add(s);
      return next;
    });
  }

  return (
    <div className="space-y-3">
      {/* Controls */}
      <div className="flex items-center gap-2 flex-wrap">
        <div className="flex items-center gap-1 rounded-[var(--radius-md)] border border-border bg-surface-sunken p-0.5">
          <button type="button" onClick={() => setZoom((z) => Math.max(MIN_ZOOM, z - ZOOM_STEP))}
            className="rounded-[var(--radius-sm)] p-1.5 text-foreground-muted hover:text-foreground hover:bg-surface-raised transition-colors focus-ring cursor-pointer"
            aria-label="Zoom out" title="Zoom out">
            <ZoomOut className="h-4 w-4" />
          </button>
          <span className="text-xs font-tabular text-foreground-muted px-2 min-w-[3.25rem] text-center">{Math.round(zoom * 100)}%</span>
          <button type="button" onClick={() => setZoom((z) => Math.min(MAX_ZOOM, z + ZOOM_STEP))}
            className="rounded-[var(--radius-sm)] p-1.5 text-foreground-muted hover:text-foreground hover:bg-surface-raised transition-colors focus-ring cursor-pointer"
            aria-label="Zoom in" title="Zoom in">
            <ZoomIn className="h-4 w-4" />
          </button>
          <button type="button" onClick={fitToWidth}
            className="rounded-[var(--radius-sm)] px-2 py-1 text-xs font-medium text-foreground-muted hover:text-foreground hover:bg-surface-raised transition-colors focus-ring cursor-pointer inline-flex items-center gap-1"
            aria-label="Fit to width" title="Fit to width">
            <Maximize2 className="h-3.5 w-3.5" /> Fit
          </button>
        </div>

        {/* State toggles */}
        <div className="flex flex-wrap items-center gap-1 ml-auto">
          {(["confident", "uncertain", "not_detected", "unsupported"] as const).map((s) => {
            const active = visibleStates.has(s);
            return (
              <button key={s} type="button" onClick={() => toggleState(s)}
                aria-pressed={active}
                className={`flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium transition-opacity focus-ring cursor-pointer
                  ${active ? "opacity-100" : "opacity-45 line-through"}`}
                style={{ backgroundColor: `var(--color-state-${s.replace("_", "-")}-bg)`, color: `var(--color-state-${s.replace("_", "-")}-text)` }}
                aria-label={`${active ? "Hide" : "Show"} ${s.replace("_", " ")} boxes`}>
                {active ? <Eye className="h-3 w-3" /> : <EyeOff className="h-3 w-3" />}
                {s.replace("_", " ")}
              </button>
            );
          })}
        </div>
      </div>

      {/* Image viewport */}
      <div ref={containerRef}
        className="relative overflow-hidden rounded-[var(--radius-md)] border border-border bg-surface-sunken cursor-grab active:cursor-grabbing select-none"
        style={{ aspectRatio: `${W} / ${H}`, maxHeight: 520 }}
        onWheel={handleWheel}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={() => setDragging(false)}
        onMouseLeave={() => setDragging(false)}>
        <div style={{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`, transformOrigin: "center center", width: "100%", height: "100%", position: "relative" }}
          className="transition-transform duration-75">
          {url ? (
            <img src={url} alt="Cheque image" className="absolute inset-0 h-full w-full rounded" draggable={false} />
          ) : (
            <div className="absolute inset-0 animate-pulse rounded bg-surface-sunken" />
          )}

          {/* Field overlay boxes */}
          {Object.entries(result.fields).map(([name, f]) => {
            if (!f.box || !visibleStates.has(f.state)) return null;
            const [x1, y1, x2, y2] = f.box;
            const st = STATE_STYLE[f.state];
            const dashed = f.source === "template_fallback" ? "border-dashed" : "border-solid";
            const isHovered = hover === name || highlightField === name;

            return (
              <div key={name}
                role="button"
                tabIndex={0}
                aria-label={`${FIELD_LABEL[name] ?? name}: ${f.state}`}
                onMouseEnter={() => { setHover(name); onFieldHover?.(name); }}
                onMouseLeave={() => { setHover(null); onFieldHover?.(null); }}
                onFocus={() => { setHover(name); onFieldHover?.(name); }}
                onBlur={() => { setHover(null); onFieldHover?.(null); }}
                onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onFieldClick?.(name); } }}
                onClick={(e) => {
                  e.stopPropagation();
                  if (dragDist.current < 6) onFieldClick?.(name);
                }}
                className={`absolute border-2 ${st.border} ${dashed} transition-all duration-100 cursor-pointer focus-ring
                  ${isHovered ? "bg-brand-500/15 ring-2 ring-brand-500/60" : "hover:bg-white/15"}`}
                style={{ left: `${(x1 / W) * 100}%`, top: `${(y1 / H) * 100}%`, width: `${((x2 - x1) / W) * 100}%`, height: `${((y2 - y1) / H) * 100}%` }}>

                {isHovered && (
                  <div className="absolute left-0 top-full z-30 mt-1 w-72 rounded-[var(--radius-md)] border border-border bg-surface-overlay p-3 text-xs shadow-[var(--shadow-overlay)]"
                    style={{ pointerEvents: "none" }}>
                    <div className="mb-1.5 flex items-center gap-2 font-semibold text-foreground">
                      <span>{FIELD_LABEL[name] ?? name}</span>
                      <StateBadge state={f.state} />
                    </div>
                    <div className="text-foreground-muted">
                      Value: <span className="font-mono font-tabular text-foreground">{fieldValue(name, f.value)}</span>
                    </div>
                    <div className="text-foreground-muted">
                      Confidence: {f.confidence === null ? "—" : `${(f.confidence * 100).toFixed(1)}%`} · {f.calibration}
                    </div>
                    {f.source === "template_fallback" && (
                      <div className="mt-1 text-[var(--color-state-uncertain-text)]">Region from template fallback (lower trust)</div>
                    )}
                    {f.candidates.length > 0 && (
                      <div className="mt-1.5">
                        <span className="text-foreground-muted">Top candidates:</span>
                        <ol className="ml-3 list-decimal">
                          {f.candidates.slice(0, 3).map((c, i) => (
                            <li key={i} className="font-mono text-foreground">
                              {c.text || "∅"} <span className="text-foreground-subtle">({c.score === null ? "—" : c.score.toFixed(3)})</span>
                            </li>
                          ))}
                        </ol>
                      </div>
                    )}
                    <div className="mt-1.5 text-[11px] text-brand-600 dark:text-brand-400">Click box to inspect details</div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* Image metadata */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-foreground-muted">
        <span>Image sha256 <span className="font-mono">{result.image.sha256.slice(0, 16)}…</span> · {result.image.width}×{result.image.height}px</span>
        <span className="text-[11px] text-foreground-subtle">Scroll to zoom · Drag to pan · Dashed = template fallback</span>
      </div>
    </div>
  );
}
