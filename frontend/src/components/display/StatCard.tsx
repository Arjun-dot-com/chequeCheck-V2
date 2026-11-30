import { motion } from "motion/react";
import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import type { Tone } from "../../format";
import { Skeleton, toneText } from "../common/primitives";
import { navigate } from "../../lib/router";

const TILE: Record<Tone, string> = {
  success: "bg-success-bg", warning: "bg-warning-bg", danger: "bg-danger-bg", info: "bg-info-bg",
  neutral: "bg-neutral-bg", violet: "bg-violet-bg", accent: "bg-accent-soft",
};

/** Compact metric tile. Clickable only when it links somewhere (then it behaves like a link). */
export function StatCard({ label, value, icon: Icon, tone = "accent", hint, to, loading = false, index = 0 }: {
  label: string; value: ReactNode; icon: LucideIcon; tone?: Tone; hint?: ReactNode; to?: string; loading?: boolean; index?: number;
}) {
  const body = (
    <>
      <div className="flex items-start justify-between gap-3">
        <p className="text-[13px] font-medium text-fg-muted">{label}</p>
        <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-[9px] ${TILE[tone]} ${toneText[tone]}`}>
          <Icon className="h-4 w-4" aria-hidden />
        </span>
      </div>
      {loading ? <Skeleton className="mt-2 h-8 w-16" /> : <p className="tabular mt-1 text-[28px] font-semibold leading-9 tracking-tight text-fg">{value}</p>}
      {hint && <p className="mt-1 text-xs text-fg-subtle">{hint}</p>}
    </>
  );
  return (
    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.24, delay: index * 0.035, ease: "easeOut" }} className="h-full">
      {to ? (
        <a href={`#${to}`} onClick={(e) => { e.preventDefault(); navigate(to); }} className="card card-interactive block h-full p-4">{body}</a>
      ) : (
        <div className="card h-full p-4">{body}</div>
      )}
    </motion.div>
  );
}
