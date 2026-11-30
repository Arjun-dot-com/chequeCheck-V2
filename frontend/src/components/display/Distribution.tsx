import { motion } from "motion/react";
import type { LucideIcon } from "lucide-react";
import type { Tone } from "../../format";
import { toneText } from "../common/primitives";

const FILL: Record<Tone, string> = {
  success: "bg-success", warning: "bg-warning", danger: "bg-danger", info: "bg-info", neutral: "bg-neutral", violet: "bg-violet", accent: "bg-accent",
};

/**
 * Stacked share bar for statuses. Status colours carry meaning only alongside the legend
 * (icon + label + count), segments are separated by a 2px surface gap, and every segment has a tooltip.
 */
export function StackedBar({ items, label }: { items: { key: string; label: string; value: number; tone: Tone; icon: LucideIcon }[]; label: string }) {
  const total = items.reduce((a, b) => a + b.value, 0);
  const shown = items.filter((i) => i.value > 0);
  return (
    <figure aria-label={label}>
      <div className="flex h-3 w-full gap-[2px] overflow-hidden rounded-full bg-sunken" role="img"
        aria-label={`${label}: ${shown.map((i) => `${i.label} ${i.value}`).join(", ") || "no data"}`}>
        {shown.map((i, n) => (
          <motion.span key={i.key} title={`${i.label}: ${i.value} (${Math.round((i.value / total) * 100)}%)`}
            className={`block h-3 cursor-help ${FILL[i.tone]} ${n === 0 ? "rounded-l-full" : ""} ${n === shown.length - 1 ? "rounded-r-full" : ""}`}
            initial={{ width: 0 }} animate={{ width: `${(i.value / total) * 100}%` }} style={{ minWidth: 4 }}
            transition={{ duration: 0.6, delay: n * 0.05, ease: "easeOut" }} />
        ))}
      </div>
      <figcaption className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-3">
        {items.map((i) => (
          <div key={i.key} className="flex items-center gap-2 text-[13px]">
            <i.icon className={`h-4 w-4 shrink-0 ${toneText[i.tone]}`} aria-hidden />
            <span className="flex-1 truncate text-fg-muted">{i.label}</span>
            <span className="tabular font-semibold text-fg">{i.value}</span>
          </div>
        ))}
      </figcaption>
    </figure>
  );
}

/** Single-series horizontal bars (one accent hue); values in text ink, labelled directly. */
export function BarList({ items, onSelect }: { items: { key: string; label: string; value: number }[]; onSelect?: (key: string) => void }) {
  const max = Math.max(1, ...items.map((i) => i.value));
  return (
    <ul className="space-y-2.5">
      {items.map((i, n) => {
        const inner = (
          <>
            <div className="mb-1 flex items-center justify-between gap-2 text-[13px]">
              <span className="truncate text-fg">{i.label}</span>
              <span className="tabular font-semibold text-fg">{i.value}</span>
            </div>
            <div className="h-2 overflow-hidden rounded-full bg-sunken">
              <motion.div className="h-full rounded-full bg-accent" initial={{ width: 0 }} animate={{ width: `${(i.value / max) * 100}%` }}
                transition={{ duration: 0.5, delay: n * 0.04 }} />
            </div>
          </>
        );
        return (
          <li key={i.key}>
            {onSelect ? <button type="button" onClick={() => onSelect(i.key)} className="block w-full rounded-[6px] text-left hover:opacity-80">{inner}</button> : inner}
          </li>
        );
      })}
    </ul>
  );
}
