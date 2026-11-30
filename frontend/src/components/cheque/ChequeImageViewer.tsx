import { useCallback, useEffect, useRef, useState, type PointerEvent as RPointerEvent } from "react";
import { Eye, EyeOff, ImageOff, Maximize, Minimize, RotateCcw, ZoomIn, ZoomOut } from "lucide-react";
import type { ChequeResult, FieldState } from "../../api";
import { FIELD_LABEL, STATE_LABEL } from "../../format";
import { IconButton } from "../common/Button";
import { Skeleton } from "../common/primitives";

const MIN = 1, MAX = 5, STEP = 0.25;
const STATE_COLOR: Record<FieldState, string> = {
  confident: "var(--cc-success)", uncertain: "var(--cc-warning)", not_detected: "var(--cc-neutral)", unsupported: "var(--cc-violet)",
};

/**
 * Cheque image with zoom (buttons, Ctrl/⌘ + wheel, +/- keys), drag-to-pan (mouse, pen, touch), fullscreen and
 * per-field bounding boxes drawn in original-image coordinates. Boxes use a solid outline for confident fields,
 * dashed for uncertain/template-fallback regions — so state is not conveyed by colour alone.
 */
export function ChequeImageViewer({ result, imageUrl, imageError, selected, onSelect, maxHeight = 520 }: {
  result: ChequeResult; imageUrl: string | null; imageError?: boolean; selected?: string | null; onSelect?: (field: string) => void; maxHeight?: number;
}) {
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [boxes, setBoxes] = useState(true);
  const [hover, setHover] = useState<string | null>(null);
  const [full, setFull] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);
  const view = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; y: number; moved: number } | null>(null);
  const { width: W, height: H } = result.image;

  const clampPan = useCallback((p: { x: number; y: number }, z: number) => {
    const el = view.current;
    if (!el) return p;
    const mx = (el.clientWidth * (z - 1)) / 2, my = (el.clientHeight * (z - 1)) / 2;
    return { x: Math.max(-mx, Math.min(mx, p.x)), y: Math.max(-my, Math.min(my, p.y)) };
  }, []);
  const setZ = useCallback((fn: (z: number) => number) => {
    setZoom((z) => {
      const nz = Math.max(MIN, Math.min(MAX, fn(z)));
      setPan((p) => clampPan(p, nz));
      return nz;
    });
  }, [clampPan]);
  const reset = () => { setZoom(1); setPan({ x: 0, y: 0 }); };

  // Ctrl/⌘ + wheel zooms; a plain wheel keeps scrolling the page (no scroll hijacking).
  useEffect(() => {
    const el = view.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      e.preventDefault();
      setZ((z) => z + (e.deltaY > 0 ? -STEP : STEP));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [setZ]);

  useEffect(() => {
    const on = () => setFull(document.fullscreenElement === wrap.current);
    document.addEventListener("fullscreenchange", on);
    return () => document.removeEventListener("fullscreenchange", on);
  }, []);
  const toggleFull = async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await wrap.current?.requestFullscreen();
    } catch { /* fullscreen not permitted: no-op */ }
  };

  const onDown = (e: RPointerEvent) => {
    if (zoom === 1 || e.button !== 0) return;
    drag.current = { x: e.clientX, y: e.clientY, moved: 0 };
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  };
  const onMove = (e: RPointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.x, dy = e.clientY - d.y;
    d.moved += Math.abs(dx) + Math.abs(dy);
    d.x = e.clientX; d.y = e.clientY;
    setPan((p) => clampPan({ x: p.x + dx, y: p.y + dy }, zoom));
  };
  const onUp = () => { window.setTimeout(() => { drag.current = null; }, 0); };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.target !== e.currentTarget) return;
    if (e.key === "+" || e.key === "=") setZ((z) => z + STEP);
    else if (e.key === "-") setZ((z) => z - STEP);
    else if (e.key === "0") reset();
    else if (zoom > 1 && e.key.startsWith("Arrow")) {
      e.preventDefault();
      const d = 40;
      setPan((p) => clampPan({ x: p.x + (e.key === "ArrowLeft" ? d : e.key === "ArrowRight" ? -d : 0), y: p.y + (e.key === "ArrowUp" ? d : e.key === "ArrowDown" ? -d : 0) }, zoom));
    }
  };

  const fields = Object.entries(result.fields).filter(([, f]) => f.box && f.box.length >= 4);
  const missingBoxes = Object.keys(result.fields).length - fields.length;

  return (
    <div ref={wrap} className={`flex flex-col gap-3 ${full ? "bg-canvas p-4" : ""}`}>
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex items-center rounded-[10px] border border-line bg-sunken p-0.5">
          <IconButton icon={ZoomOut} label="Zoom out (−)" size="sm" onClick={() => setZ((z) => z - STEP)} disabled={zoom <= MIN} />
          <span className="tabular w-12 text-center text-xs font-medium text-fg-muted" aria-live="polite">{Math.round(zoom * 100)}%</span>
          <IconButton icon={ZoomIn} label="Zoom in (+)" size="sm" onClick={() => setZ((z) => z + STEP)} disabled={zoom >= MAX} />
          <IconButton icon={RotateCcw} label="Reset view (0)" size="sm" onClick={reset} disabled={zoom === 1 && pan.x === 0 && pan.y === 0} />
        </div>
        <button type="button" onClick={() => setBoxes((b) => !b)} aria-pressed={boxes}
          className={`btn btn-sm ${boxes ? "btn-secondary" : "btn-ghost"}`}>
          {boxes ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />} Field overlays
        </button>
        <div className="ml-auto flex items-center gap-2">
          <IconButton icon={full ? Minimize : Maximize} label={full ? "Exit fullscreen" : "Fullscreen"} size="sm" variant="secondary" onClick={toggleFull} />
        </div>
      </div>

      <div ref={view} tabIndex={0} onKeyDown={onKey} role="group"
        aria-label={`Cheque image, ${W} by ${H} pixels. Use plus and minus to zoom, arrow keys to pan.`}
        className={`relative w-full touch-none select-none overflow-hidden rounded-[12px] border border-line bg-[repeating-conic-gradient(var(--cc-sunken)_0_25%,var(--cc-surface)_0_50%)] bg-[length:16px_16px] ${zoom > 1 ? "cursor-grab active:cursor-grabbing" : ""}`}
        style={{ aspectRatio: `${W} / ${H}`, maxHeight: full ? "calc(100vh - 140px)" : maxHeight }}
        onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}>
        <div className="absolute inset-0 transition-transform duration-100 ease-out"
          style={{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`, transformOrigin: "center" }}>
          {imageError ? (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-sm text-fg-muted"><ImageOff className="h-6 w-6" />Image unavailable</div>
          ) : imageUrl ? (
            <img src={imageUrl} alt={`Cheque ${result.id}`} draggable={false} className="absolute inset-0 h-full w-full object-fill" />
          ) : <Skeleton className="absolute inset-0 rounded-none" />}

          {boxes && imageUrl && fields.map(([name, f]) => {
            const [x1, y1, x2, y2] = f.box!;
            const isSel = selected === name, isHover = hover === name;
            const color = STATE_COLOR[f.state];
            const dashed = f.state !== "confident" || f.source === "template_fallback";
            return (
              <button key={name} type="button"
                aria-label={`${FIELD_LABEL[name] ?? name}: ${STATE_LABEL[f.state]}${f.source === "template_fallback" ? ", template fallback region" : ""}`}
                aria-pressed={isSel}
                onClick={(e) => { e.stopPropagation(); if (!drag.current || drag.current.moved < 6) onSelect?.(name); }}
                onMouseEnter={() => setHover(name)} onMouseLeave={() => setHover(null)} onFocus={() => setHover(name)} onBlur={() => setHover(null)}
                className="absolute rounded-[3px] transition-[box-shadow,background-color] duration-150 focus:outline-none"
                style={{
                  left: `${(x1 / W) * 100}%`, top: `${(y1 / H) * 100}%`, width: `${((x2 - x1) / W) * 100}%`, height: `${((y2 - y1) / H) * 100}%`,
                  border: `${(isSel ? 2.5 : 1.75) / zoom}px ${dashed ? "dashed" : "solid"} ${color}`,
                  background: isSel || isHover ? `color-mix(in srgb, ${color} 16%, transparent)` : "transparent",
                  boxShadow: isSel ? `0 0 0 ${3 / zoom}px color-mix(in srgb, var(--cc-accent) 45%, transparent)` : undefined,
                }}>
                {(
                  <span className="pointer-events-none absolute left-0 whitespace-nowrap rounded-[3px] px-1 font-semibold text-white"
                    style={{ bottom: "100%", marginBottom: 2 / zoom, background: color, fontSize: 10 / zoom, lineHeight: `${14 / zoom}px`, opacity: isSel || isHover ? 1 : 0.85 }}>
                    {FIELD_LABEL[name] ?? name}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-fg-muted">
        {(["confident", "uncertain", "not_detected", "unsupported"] as FieldState[]).map((s) => (
          <span key={s} className="inline-flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-4 rounded-[2px]" style={{ border: `1.5px ${s === "confident" ? "solid" : "dashed"} ${STATE_COLOR[s]}` }} aria-hidden />
            {STATE_LABEL[s]}
          </span>
        ))}
        <span className="ml-auto text-fg-subtle">Ctrl + scroll to zoom · drag to pan{missingBoxes > 0 ? ` · ${missingBoxes} field(s) without a region` : ""}</span>
      </div>
    </div>
  );
}
