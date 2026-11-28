import { useEffect, useRef } from "react";
import { AnimatePresence, motion } from "motion/react";
import type { ChequeResult, FieldState, Outcome } from "../api";
import { CHECK_GROUPS, FIELD_LABEL, fieldValue } from "../format";
import { Accordion, Badge, Card, DecisionBanner, OutcomeBadge, StateBadge } from "./ui";
import {
  ChevronDown, ChevronRight, AlertTriangle, Info,
  CheckCircle2, XCircle, ShieldAlert, ShieldQuestion,
} from "lucide-react";

/* ═══════════════════════════════════════════════════════════════
   STATE LEGEND
   ═══════════════════════════════════════════════════════════════ */
export function StateLegend() {
  const states: FieldState[] = ["confident", "uncertain", "not_detected", "unsupported"];
  return (
    <div className="flex flex-wrap gap-1.5">
      {states.map((s) => (
        <StateBadge key={s} state={s} />
      ))}
    </div>
  );
}

/* ═══════════════════════════════════════════════════════════════
   DECISION HERO BANNER
   ═══════════════════════════════════════════════════════════════ */
export function DecisionHero({ r }: { r: ChequeResult }) {
  const d = r.decision;
  if (!d) return (
    <div className="rounded-[var(--radius-lg)] border border-border bg-surface-sunken px-5 py-4 flex items-center gap-3">
      <div className="animate-spin h-5 w-5 border-2 border-brand-600 border-t-transparent rounded-full" />
      <span className="text-sm text-foreground-muted">Processing… (stage {r.stage})</span>
    </div>
  );

  return (
    <DecisionBanner outcome={d.outcome}>
      <div className="space-y-2 mt-1">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span>Deciding rule: <strong>{d.deciding_rule}</strong></span>
          <span className="opacity-75">· step {d.step}</span>
          {d.release_date && <span>· release date {d.release_date}</span>}
          {r.risk && (
            <Badge className="bg-white/60 dark:bg-black/30 text-inherit border border-current/20">
              <AlertTriangle className="h-3 w-3 shrink-0" /> Risk band: {r.risk.band} (uncalibrated)
            </Badge>
          )}
        </div>

        {d.reasons.length > 0 && (
          <ul className="list-disc pl-5 text-sm space-y-0.5">
            {d.reasons.slice(0, 6).map((x, i) => <li key={i}>{x}</li>)}
          </ul>
        )}
        {d.return_reasons.length > 0 && (
          <div className="text-sm font-medium">Return reasons: {d.return_reasons.join("; ")}</div>
        )}

        {r.review.final_outcome && (
          <div className="rounded-[var(--radius-md)] bg-white/50 dark:bg-black/25 px-3 py-2 text-sm">
            Human final outcome: <strong>{r.review.final_outcome}</strong> by {r.review.final_by} at {r.review.final_at}
          </div>
        )}
        {!r.review.final_outcome && r.review.proposed_outcome && (
          <div className="rounded-[var(--radius-md)] bg-white/50 dark:bg-black/25 px-3 py-2 text-sm">
            Reviewer proposed <strong>{r.review.proposed_outcome}</strong> — awaiting checker confirmation
          </div>
        )}
      </div>
    </DecisionBanner>
  );
}

/* ═══════════════════════════════════════════════════════════════
   CLIENT-SIDE CROP PREVIEW (from loaded cheque image + box)
   ═══════════════════════════════════════════════════════════════ */
function FieldCropPreview({ imageUrl, box, label }: { imageUrl: string; box: number[]; label: string }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !imageUrl || box.length < 4) return;
    const [x1, y1, x2, y2] = box;
    const w = Math.max(1, x2 - x1);
    const h = Math.max(1, y2 - y1);
    let alive = true;
    const img = new Image();
    img.onload = () => {
      if (!alive || !canvasRef.current) return;
      const maxW = 360;
      const scale = Math.min(1, maxW / w);
      canvas.width = Math.max(1, Math.round(w * scale));
      canvas.height = Math.max(1, Math.round(h * scale));
      const ctx = canvas.getContext("2d");
      if (ctx) ctx.drawImage(img, x1, y1, w, h, 0, 0, canvas.width, canvas.height);
    };
    img.src = imageUrl;
    return () => { alive = false; };
  }, [imageUrl, box]);

  return (
    <div className="rounded-[var(--radius-sm)] border border-border bg-surface-raised p-2 inline-block max-w-full">
      <div className="text-[11px] text-foreground-muted mb-1">Crop region [{box.map((n) => Math.round(n)).join(", ")}]</div>
      <canvas ref={canvasRef} aria-label={`${label} crop preview`} className="max-w-full rounded border border-border-muted" />
    </div>
  );
}

/* ═══════════════════════════════════════════════════════════════
   PROVENANCE STEP RENDERER
   ═══════════════════════════════════════════════════════════════ */
function ProvenanceSteps({ steps }: { steps: Record<string, unknown>[] }) {
  if (!steps.length) return null;
  return (
    <div className="text-xs space-y-1">
      <span className="text-foreground-muted font-medium">Processing & normalisation steps:</span>
      <ol className="ml-4 list-decimal space-y-1 text-foreground-muted">
        {steps.map((st, idx) => {
          const stepName = String(st.step ?? `step ${idx + 1}`);
          const detailParts: string[] = [];
          if (st.source) detailParts.push(`source=${String(st.source)}`);
          if (typeof st.detector_confidence === "number") detailParts.push(`det_conf=${st.detector_confidence.toFixed(3)}`);
          if (st.crop_sha256) detailParts.push(`crop_sha256=${String(st.crop_sha256).slice(0, 12)}…`);
          if (st.method) detailParts.push(`method=${String(st.method)}`);
          if (Array.isArray(st.steps)) detailParts.push(st.steps.map((x) => JSON.stringify(x)).join(", "));
          if (st.reason) detailParts.push(String(st.reason));
          return (
            <li key={idx}>
              <span className="font-mono text-foreground">{stepName}</span>
              {detailParts.length > 0 && <span className="ml-1.5 text-foreground-subtle">({detailParts.join(" · ")})</span>}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/* ═══════════════════════════════════════════════════════════════
   FIELD CARDS — with expandable "How we got this" drawer
   ═══════════════════════════════════════════════════════════════ */
export function FieldCards({ r, highlightField, expandedField, onExpandChange, onFieldHover, imageUrl }: {
  r: ChequeResult;
  highlightField: string | null;
  expandedField: string | null;
  onExpandChange: (name: string | null) => void;
  onFieldHover?: (name: string | null) => void;
  imageUrl?: string | null;
}) {
  const rowRefs = useRef<Record<string, HTMLDivElement | null>>({});

  useEffect(() => {
    if (expandedField && rowRefs.current[expandedField]) {
      rowRefs.current[expandedField]?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, [expandedField]);

  return (
    <Card title={`Extracted fields${r.run ? ` (run ${r.run})` : ""}`}>
      <div className="space-y-2">
        {Object.entries(r.fields).map(([name, f]) => {
          const isHighlighted = highlightField === name;
          const isExpanded = expandedField === name;
          return (
            <div key={name}
              ref={(el) => { rowRefs.current[name] = el; }}
              className={`rounded-[var(--radius-md)] border transition-all duration-150
                ${isHighlighted ? "border-brand-500 ring-2 ring-brand-500/30" : "border-border hover:border-brand-400"}
                ${isExpanded ? "bg-surface-sunken" : "bg-surface-raised"}`}
              onMouseEnter={() => onFieldHover?.(name)}
              onMouseLeave={() => onFieldHover?.(null)}>

              {/* Header */}
              <button type="button"
                onClick={() => onExpandChange(isExpanded ? null : name)}
                aria-expanded={isExpanded}
                className="flex w-full items-center gap-3 px-4 py-3 text-left focus-ring rounded-[var(--radius-md)] cursor-pointer">
                {isExpanded ? <ChevronDown className="h-4 w-4 text-foreground-muted shrink-0" /> : <ChevronRight className="h-4 w-4 text-foreground-muted shrink-0" />}
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-sm font-medium text-foreground">{FIELD_LABEL[name] ?? name}</span>
                    <StateBadge state={f.state} />
                    {f.source === "template_fallback" && (
                      <Badge className="bg-[var(--color-state-uncertain-bg)] text-[var(--color-state-uncertain-text)]">template fallback</Badge>
                    )}
                  </div>
                  <div className="mt-1 text-sm text-foreground font-mono font-tabular break-words">{fieldValue(name, f.value)}</div>
                </div>
                <div className="shrink-0 text-right">
                  {f.confidence !== null ? (
                    <div className="flex items-center gap-2 justify-end">
                      <div className="w-16 h-1.5 bg-surface-sunken rounded-full overflow-hidden border border-border-muted">
                        <div className="h-full rounded-full bg-brand-600 dark:bg-brand-400" style={{ width: `${Math.round(f.confidence * 100)}%` }} />
                      </div>
                      <span className="text-xs font-tabular text-foreground w-11 text-right">{(f.confidence * 100).toFixed(1)}%</span>
                    </div>
                  ) : (
                    <span className="text-xs font-tabular text-foreground-muted">—</span>
                  )}
                  <div className="text-[11px] text-foreground-muted mt-0.5">{f.calibration}</div>
                </div>
              </button>

              {/* Expandable provenance drawer */}
              <AnimatePresence initial={false}>
                {isExpanded && (
                  <motion.div
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: "auto" }}
                    exit={{ opacity: 0, height: 0 }}
                    transition={{ duration: 0.16 }}
                    className="overflow-hidden border-t border-border-muted"
                  >
                    <div className="px-4 py-3 space-y-3">
                      <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                        <Info className="h-3.5 w-3.5 text-brand-600 dark:text-brand-400" /> How we got this
                      </div>

                      {imageUrl && f.box && (
                        <FieldCropPreview imageUrl={imageUrl} box={f.box} label={FIELD_LABEL[name] ?? name} />
                      )}

                      {f.model_ids.length > 0 && (
                        <div className="text-xs text-foreground-muted">
                          <span className="font-medium">Model ID / version:</span>{" "}
                          <span className="font-mono text-foreground">{f.model_ids.join(", ")}</span>
                        </div>
                      )}

                      {f.raw_text !== null && (
                        <div className="text-xs">
                          <span className="text-foreground-muted font-medium">Raw output: </span>
                          <span className="font-mono text-foreground">{f.raw_text || "∅"}</span>
                        </div>
                      )}

                      {f.candidates.length > 0 && (
                        <div className="text-xs">
                          <span className="text-foreground-muted font-medium">Top candidates:</span>
                          <ol className="mt-1 ml-4 list-decimal space-y-0.5">
                            {f.candidates.slice(0, 5).map((c, i) => (
                              <li key={i} className="font-mono text-foreground">
                                {c.text || "∅"}
                                <span className="text-foreground-muted ml-1.5">
                                  (score: {c.score === null ? "—" : c.score.toFixed(3)})
                                </span>
                                {c.parse_error && <span className="text-[var(--color-outcome-fail-verified-text)] ml-1.5">[{c.parse_error}]</span>}
                              </li>
                            ))}
                          </ol>
                        </div>
                      )}

                      {f.provenance && f.provenance.length > 0 && (
                        <ProvenanceSteps steps={f.provenance} />
                      )}

                      {f.source && (
                        <div className="text-xs text-foreground-muted">
                          <span className="font-medium">Region source:</span> {f.source}
                          {f.source === "template_fallback" && (
                            <span className="ml-1 text-[var(--color-state-uncertain-text)]">(lower trust — region from template fallback)</span>
                          )}
                        </div>
                      )}

                      {f.reasons.length > 0 && (
                        <div className="text-xs text-foreground-muted space-y-0.5">
                          <span className="font-medium">Notes:</span>
                          {f.reasons.map((reason, i) => <div key={i}>• {reason}</div>)}
                        </div>
                      )}
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          );
        })}
      </div>
    </Card>
  );
}

/* ═══════════════════════════════════════════════════════════════
   CHECKS LIST — grouped accordions with outcome counts
   ═══════════════════════════════════════════════════════════════ */
function outcomeCountSummary(items: ChequeResult["checks"]) {
  const counts: Partial<Record<Outcome, number>> = {};
  for (const c of items) counts[c.outcome] = (counts[c.outcome] ?? 0) + 1;
  return counts;
}

export function ChecksList({ r }: { r: ChequeResult }) {
  return (
    <Card title="Validation checks">
      <div className="space-y-2">
        {CHECK_GROUPS.map((g) => {
          const items = r.checks.filter((c) => g.match(c.rule_id));
          if (!items.length) return null;
          const counts = outcomeCountSummary(items);
          const hasFail = items.some((c) => c.outcome === "fail_verified" || c.outcome === "fail_unverified");
          const hasNotChecked = items.some((c) => c.outcome === "not_checked");

          return (
            <Accordion key={g.name} title={g.name} defaultOpen={hasFail || hasNotChecked}
              right={
                <div className="flex flex-wrap gap-1.5">
                  {counts.pass && (
                    <Badge className="bg-[var(--color-outcome-pass-bg)] text-[var(--color-outcome-pass-text)]">
                      <CheckCircle2 className="h-3 w-3" /> {counts.pass}
                    </Badge>
                  )}
                  {counts.fail_verified && (
                    <Badge className="bg-[var(--color-outcome-fail-verified-bg)] text-[var(--color-outcome-fail-verified-text)]">
                      <XCircle className="h-3 w-3" /> {counts.fail_verified}
                    </Badge>
                  )}
                  {counts.fail_unverified && (
                    <Badge className="bg-[var(--color-outcome-fail-unverified-bg)] text-[var(--color-outcome-fail-unverified-text)]">
                      <ShieldAlert className="h-3 w-3" /> {counts.fail_unverified}
                    </Badge>
                  )}
                  {counts.not_checked && (
                    <Badge className="bg-[var(--color-outcome-not-checked-bg)] text-[var(--color-outcome-not-checked-text)] border border-dashed border-[var(--color-outcome-not-checked)]">
                      <ShieldQuestion className="h-3 w-3" /> {counts.not_checked}
                    </Badge>
                  )}
                  {counts.not_applicable && (
                    <Badge className="bg-[var(--color-outcome-not-applicable-bg)] text-[var(--color-outcome-not-applicable-text)]">
                      {counts.not_applicable} N/A
                    </Badge>
                  )}
                </div>
              }>
              <ul className="space-y-2.5">
                {items.map((c) => (
                  <li key={c.rule_id} className="flex flex-wrap items-start gap-2 text-sm border-b border-border-muted last:border-b-0 pb-2 last:pb-0">
                    <span className="shrink-0 font-mono text-xs font-semibold text-foreground-muted w-12 pt-0.5">{c.rule_id}</span>
                    <OutcomeBadge outcome={c.outcome} />
                    <span className="text-xs text-foreground-subtle pt-0.5">
                      {c.requirement}{c.hard ? " · hard" : ""}
                    </span>
                    <span className="basis-full sm:basis-auto sm:flex-1 text-foreground-muted text-sm">
                      {c.outcome === "not_checked" ? `Not checked: ${c.reason}` : c.reason}
                    </span>
                  </li>
                ))}
              </ul>
            </Accordion>
          );
        })}
      </div>
    </Card>
  );
}
