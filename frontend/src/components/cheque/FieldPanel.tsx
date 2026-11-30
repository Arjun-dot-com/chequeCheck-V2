import { useEffect, useRef } from "react";
import { AnimatePresence, motion } from "motion/react";
import { ChevronDown, Cpu, Crop, History, ListOrdered, ScanText, UserPen } from "lucide-react";
import type { ChequeResult, FieldResult } from "../../api";
import { FIELD_LABEL, FIELD_ORDER, STATE_LABEL, fieldValue } from "../../format";
import { Badge, SectionLabel } from "../common/primitives";
import { FieldStateBadge, fieldTone } from "../display/StatusBadge";

/** Confidence bar. A missing score is shown as "no model score" — never as 100%. */
export function ConfidenceIndicator({ f }: { f: FieldResult }) {
  if (f.calibration === "human_review") {
    return <span className="inline-flex items-center gap-1 text-xs font-medium text-accent-text"><UserPen className="h-3.5 w-3.5" aria-hidden />Entered by receiver</span>;
  }
  if (f.confidence === null) return <span className="text-xs text-fg-subtle">No model score</span>;
  const pct = Math.max(0, Math.min(100, f.confidence * 100));
  const tone = fieldTone(f.state);
  const BAR: Record<string, string> = { success: "bg-success", warning: "bg-warning", neutral: "bg-neutral", violet: "bg-violet" };
  const bar = BAR[tone] ?? "bg-accent";
  return (
    <div className="flex items-center gap-2" title={`Model score ${pct.toFixed(1)}% (${f.calibration})`}>
      <div className="h-1.5 w-16 overflow-hidden rounded-full bg-sunken" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(pct)} aria-label="Model score">
        <motion.div className={`h-full rounded-full ${bar}`} initial={{ width: 0 }} animate={{ width: `${pct}%` }} transition={{ duration: 0.5, ease: "easeOut" }} />
      </div>
      <span className="tabular w-12 text-right text-xs font-medium text-fg">{pct.toFixed(1)}%</span>
    </div>
  );
}

function CropPreview({ imageUrl, box, label }: { imageUrl: string; box: number[]; label: string }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current;
    if (!c || box.length < 4) return;
    const [x1, y1, x2, y2] = box;
    const w = Math.max(1, x2 - x1), h = Math.max(1, y2 - y1);
    let alive = true;
    const img = new Image();
    img.onload = () => {
      if (!alive) return;
      const scale = Math.min(1, 420 / w);
      c.width = Math.round(w * scale); c.height = Math.round(h * scale);
      c.getContext("2d")?.drawImage(img, x1, y1, w, h, 0, 0, c.width, c.height);
    };
    img.src = imageUrl;
    return () => { alive = false; };
  }, [imageUrl, box]);
  return <canvas ref={ref} aria-label={`${label} crop`} className="max-w-full rounded-[6px] border border-line bg-white" />;
}

/** "How we got this" — model ids, raw output, candidates, provenance chain, notes. */
export function ProvenancePanel({ name, f, imageUrl }: { name: string; f: FieldResult; imageUrl: string | null }) {
  const steps = f.provenance ?? [];
  const human = steps.filter((s) => s.step === "human_correction");
  return (
    <div className="space-y-4 text-[13px]">
      {imageUrl && f.box && (
        <div>
          <SectionLabel className="mb-1.5 flex items-center gap-1.5"><Crop className="h-3.5 w-3.5" />Region read</SectionLabel>
          <CropPreview imageUrl={imageUrl} box={f.box} label={FIELD_LABEL[name] ?? name} />
          <p className="mt-1 text-xs text-fg-subtle">
            Source: {f.source ?? "—"}{f.source === "template_fallback" && <span className="text-warning"> — region from template fallback (lower trust)</span>}
          </p>
        </div>
      )}
      {human.length > 0 && (
        <div>
          <SectionLabel className="mb-1.5 flex items-center gap-1.5"><History className="h-3.5 w-3.5" />Human correction</SectionLabel>
          {human.map((h, i) => (
            <div key={i} className="rounded-[8px] border border-accent/30 bg-accent-soft px-3 py-2">
              <p><span className="text-fg-muted">Original model value: </span><span className="font-mono text-fg line-through decoration-fg-subtle">{fieldValue(name, h.previous_value)}</span>
                <span className="text-fg-muted"> ({String(h.previous_state ?? "—")}{typeof h.previous_confidence === "number" ? `, ${(h.previous_confidence * 100).toFixed(1)}%` : ""})</span></p>
              <p className="mt-0.5 text-fg-muted">By <strong className="text-fg">{String(h.by)}</strong> · {String(h.reason ?? "")}</p>
            </div>
          ))}
        </div>
      )}
      {f.model_ids.length > 0 && (
        <div>
          <SectionLabel className="mb-1.5 flex items-center gap-1.5"><Cpu className="h-3.5 w-3.5" />Models</SectionLabel>
          <div className="flex flex-wrap gap-1.5">{f.model_ids.map((m) => <Badge key={m} tone="neutral" className="font-mono">{m}</Badge>)}</div>
        </div>
      )}
      {f.raw_text !== null && (
        <div>
          <SectionLabel className="mb-1 flex items-center gap-1.5"><ScanText className="h-3.5 w-3.5" />Raw model output</SectionLabel>
          <p className="rounded-[6px] bg-sunken px-2.5 py-1.5 font-mono text-fg">{f.raw_text || "∅"}</p>
        </div>
      )}
      {f.candidates.length > 0 && (
        <div>
          <SectionLabel className="mb-1 flex items-center gap-1.5"><ListOrdered className="h-3.5 w-3.5" />Candidates by reading path</SectionLabel>
          <ol className="space-y-1">
            {f.candidates.slice(0, 9).map((c, i) => (
              <li key={i} className="flex flex-wrap items-center gap-2">
                <span className="tabular w-4 text-fg-subtle">{i + 1}.</span>
                <span className="min-w-0 flex-1 truncate font-mono text-fg">{c.text || "∅"}</span>
                {c.meta?.source && <Badge tone={String(c.meta.source).includes(":") ? "info" : "neutral"}>{String(c.meta.source).replace(/^unconstrained$/, "primary")}</Badge>}
                <span className="tabular text-xs text-fg-muted">{c.score === null ? "no score" : c.score.toFixed(3)}</span>
                {c.parse_error && <Badge tone="danger">{c.parse_error}</Badge>}
              </li>
            ))}
          </ol>
        </div>
      )}
      {steps.length > 0 && (
        <div>
          <SectionLabel className="mb-1">Processing steps</SectionLabel>
          <ol className="relative ml-1.5 space-y-1.5 border-l border-line pl-4">
            {steps.map((st, i) => {
              const parts: string[] = [];
              if (st.source) parts.push(`source ${String(st.source)}`);
              if (typeof st.detector_confidence === "number") parts.push(`detector ${(st.detector_confidence as number).toFixed(3)}`);
              if (st.method) parts.push(String(st.method));
              if (st.crop_sha256) parts.push(`crop ${String(st.crop_sha256).slice(0, 10)}…`);
              if (st.reason) parts.push(String(st.reason));
              return (
                <li key={i} className="relative">
                  <span className="absolute -left-[21px] top-1.5 h-2 w-2 rounded-full border border-line bg-surface" aria-hidden />
                  <span className="font-mono text-fg">{String(st.step ?? `step ${i + 1}`)}</span>
                  {parts.length > 0 && <span className="text-fg-subtle"> · {parts.join(" · ")}</span>}
                </li>
              );
            })}
          </ol>
        </div>
      )}
      {f.reasons.length > 0 && (
        <div>
          <SectionLabel className="mb-1">Notes</SectionLabel>
          <ul className="list-disc space-y-0.5 pl-4 text-fg-muted">{f.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
        </div>
      )}
    </div>
  );
}

export function ExtractedFieldCard({ name, f, expanded, selected, onToggle, imageUrl, original }: {
  name: string; f: FieldResult; expanded: boolean; selected: boolean; onToggle: () => void; imageUrl: string | null;
  /** When showing a corrected run, the run-0 field for before/after comparison. */
  original?: FieldResult;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { if (selected) ref.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }); }, [selected]);
  const changed = original && JSON.stringify(original.value) !== JSON.stringify(f.value);
  const needsAttention = f.state !== "confident";
  return (
    <div ref={ref} className={`rounded-[10px] border transition-all duration-200 ${selected ? "border-accent shadow-[0_0_0_3px_var(--cc-accent-soft)]" : "border-line hover:border-accent/40"} ${expanded ? "bg-sunken/60" : "bg-surface"}`}>
      <button type="button" onClick={onToggle} aria-expanded={expanded} className="flex w-full items-start gap-3 rounded-[10px] px-4 py-3 text-left">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[13px] font-semibold text-fg">{FIELD_LABEL[name] ?? name}</span>
            <FieldStateBadge state={f.state} />
            {needsAttention && <Badge tone="warning">Needs confirmation</Badge>}
            {changed && <Badge tone="accent" icon={UserPen}>Corrected</Badge>}
          </div>
          {changed && <p className="mt-1.5 break-words font-mono text-[13px] text-fg-subtle line-through">{fieldValue(name, original!.value)}</p>}
          <p className={`mt-1 break-words font-mono text-sm tabular ${f.value === null ? "text-fg-subtle" : "text-fg"}`}>{fieldValue(name, f.value)}</p>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1.5 pt-0.5">
          <ConfidenceIndicator f={f} />
          <ChevronDown className={`h-4 w-4 text-fg-subtle transition-transform duration-200 ${expanded ? "rotate-180" : ""}`} aria-hidden />
        </div>
      </button>
      <AnimatePresence initial={false}>
        {expanded && (
          <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.2 }} className="overflow-hidden">
            <div className="border-t border-line-soft px-4 py-3.5"><ProvenancePanel name={name} f={f} imageUrl={imageUrl} /></div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

export function FieldList({ r, original, selected, onSelect, imageUrl }: {
  r: ChequeResult; original?: ChequeResult | null; selected: string | null; onSelect: (f: string | null) => void; imageUrl: string | null;
}) {
  const names = [...FIELD_ORDER.filter((n) => r.fields[n]), ...Object.keys(r.fields).filter((n) => !FIELD_ORDER.includes(n))];
  const counts = names.reduce<Record<string, number>>((m, n) => { const s = r.fields[n].state; m[s] = (m[s] ?? 0) + 1; return m; }, {});
  return (
    <div className="space-y-2.5">
      <p className="text-xs text-fg-muted">
        {Object.entries(counts).map(([s, n], i) => <span key={s}>{i > 0 && " · "}{n} {STATE_LABEL[s as keyof typeof STATE_LABEL].toLowerCase()}</span>)}
        {" — "}select a field to see how it was read.
      </p>
      {names.map((n) => (
        <ExtractedFieldCard key={n} name={n} f={r.fields[n]} original={original?.fields[n]} imageUrl={imageUrl}
          expanded={selected === n} selected={selected === n} onToggle={() => onSelect(selected === n ? null : n)} />
      ))}
    </div>
  );
}
