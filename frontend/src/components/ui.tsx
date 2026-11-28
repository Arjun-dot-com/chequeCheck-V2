import type { ReactNode, ButtonHTMLAttributes, HTMLAttributes } from "react";
import { useState, useEffect } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  CheckCircle2, AlertTriangle, XCircle, AlertCircle, MinusCircle, Circle,
  ChevronDown, ChevronRight, X, Loader2, Inbox,
  ShieldCheck, ShieldAlert, ShieldX, ShieldQuestion, ShieldOff, Shield,
} from "lucide-react";
import type { FieldState, Outcome } from "../api";

/* ════════════════════════════════════════════════════════════════
   BUTTON
   ════════════════════════════════════════════════════════════════ */
const BUTTON_VARIANTS = {
  primary: "bg-brand-600 text-white hover:bg-brand-700 active:bg-brand-800 shadow-sm",
  secondary: "bg-surface-raised text-foreground border border-border hover:bg-surface-sunken active:bg-surface-sunken",
  danger: "bg-[#dc2626] text-white hover:bg-[#b91c1c] active:bg-[#991b1b] shadow-sm dark:bg-[#b91c1c] dark:hover:bg-[#991b1b]",
  ghost: "text-foreground-muted hover:text-foreground hover:bg-surface-sunken active:bg-surface-sunken",
} as const;
type ButtonVariant = keyof typeof BUTTON_VARIANTS;

export function Button({ children, variant = "primary", size = "md", className = "", type = "button", ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant; size?: "sm" | "md" | "lg" }) {
  const sz = { sm: "px-2.5 py-1.5 text-xs", md: "px-3.5 py-2 text-sm", lg: "px-5 py-2.5 text-base" }[size];
  return (
    <button type={type} {...props}
      className={`inline-flex items-center justify-center gap-2 font-medium rounded-[var(--radius-md)] transition-colors duration-[var(--transition-fast)] focus-ring disabled:opacity-50 disabled:pointer-events-none cursor-pointer ${BUTTON_VARIANTS[variant]} ${sz} ${className}`}>
      {children}
    </button>
  );
}

/* ════════════════════════════════════════════════════════════════
   CARD
   ════════════════════════════════════════════════════════════════ */
export function Card({ title, children, right, className = "" }:
  { title?: string; children: ReactNode; right?: ReactNode; className?: string }) {
  return (
    <section className={`rounded-[var(--radius-lg)] border border-border bg-surface-raised shadow-[var(--shadow-card)] transition-shadow duration-[var(--transition-fast)] hover:shadow-[var(--shadow-raised)] ${className}`}>
      {title && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border-muted px-5 py-3">
          <h2 className="text-sm font-semibold text-foreground">{title}</h2>
          {right}
        </div>
      )}
      <div className="p-5">{children}</div>
    </section>
  );
}

/* ════════════════════════════════════════════════════════════════
   BADGE (generic)
   ════════════════════════════════════════════════════════════════ */
export function Badge({ children, className = "", ...props }: HTMLAttributes<HTMLSpanElement>) {
  return (
    <span {...props}
      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium transition-colors duration-[var(--transition-fast)] ${className}`}>
      {children}
    </span>
  );
}

/* ════════════════════════════════════════════════════════════════
   STATE BADGE — field extraction states
   Icon + text; never colour alone.
   ════════════════════════════════════════════════════════════════ */
const STATE_ICONS: Record<FieldState, typeof CheckCircle2> = {
  confident: CheckCircle2,
  uncertain: AlertTriangle,
  not_detected: Circle,
  unsupported: MinusCircle,
};
const STATE_LABELS: Record<FieldState, string> = {
  confident: "Confident",
  uncertain: "Uncertain",
  not_detected: "Not detected",
  unsupported: "Unsupported",
};

export function StateBadge({ state }: { state: FieldState }) {
  const Icon = STATE_ICONS[state];
  const styles: Record<FieldState, string> = {
    confident: "bg-[var(--color-state-confident-bg)] text-[var(--color-state-confident-text)]",
    uncertain: "bg-[var(--color-state-uncertain-bg)] text-[var(--color-state-uncertain-text)]",
    not_detected: "bg-[var(--color-state-not-detected-bg)] text-[var(--color-state-not-detected-text)]",
    unsupported: "bg-[var(--color-state-unsupported-bg)] text-[var(--color-state-unsupported-text)]",
  };
  return (
    <Badge className={styles[state]}>
      <Icon className="h-3 w-3 shrink-0" aria-hidden /> {STATE_LABELS[state]}
    </Badge>
  );
}

/* ════════════════════════════════════════════════════════════════
   OUTCOME BADGE — check outcomes
   ════════════════════════════════════════════════════════════════ */
const OUTCOME_ICONS: Record<Outcome, typeof CheckCircle2> = {
  pass: ShieldCheck,
  fail_verified: ShieldX,
  fail_unverified: ShieldAlert,
  not_checked: ShieldQuestion,
  not_applicable: ShieldOff,
};
const OUTCOME_LABELS: Record<Outcome, string> = {
  pass: "Pass",
  fail_verified: "Fail (verified)",
  fail_unverified: "Fail (unverified)",
  not_checked: "Not checked",
  not_applicable: "N/A",
};

export function OutcomeBadge({ outcome }: { outcome: Outcome }) {
  const Icon = OUTCOME_ICONS[outcome];
  const styles: Record<Outcome, string> = {
    pass: "bg-[var(--color-outcome-pass-bg)] text-[var(--color-outcome-pass-text)]",
    fail_verified: "bg-[var(--color-outcome-fail-verified-bg)] text-[var(--color-outcome-fail-verified-text)]",
    fail_unverified: "bg-[var(--color-outcome-fail-unverified-bg)] text-[var(--color-outcome-fail-unverified-text)]",
    not_checked: "bg-[var(--color-outcome-not-checked-bg)] text-[var(--color-outcome-not-checked-text)] border border-dashed border-[var(--color-outcome-not-checked)]",
    not_applicable: "bg-[var(--color-outcome-not-applicable-bg)] text-[var(--color-outcome-not-applicable-text)]",
  };
  return (
    <Badge className={styles[outcome]}>
      <Icon className="h-3 w-3 shrink-0" aria-hidden /> {OUTCOME_LABELS[outcome]}
    </Badge>
  );
}

/* ════════════════════════════════════════════════════════════════
   DECISION BANNER — hero banner for cheque outcomes
   ════════════════════════════════════════════════════════════════ */
const DECISION_CFG: Record<string, { label: string; icon: typeof Shield; bg: string; border: string; text: string }> = {
  APPROVED: {
    label: "Approved",
    icon: ShieldCheck,
    bg: "bg-[var(--color-decision-approved-bg)]",
    border: "border-[var(--color-decision-approved-border)]",
    text: "text-[var(--color-decision-approved)]",
  },
  REJECTED: {
    label: "Rejected",
    icon: ShieldX,
    bg: "bg-[var(--color-decision-rejected-bg)]",
    border: "border-[var(--color-decision-rejected-border)]",
    text: "text-[var(--color-decision-rejected)]",
  },
  NEEDS_REVIEW: {
    label: "Needs review — flagged for review",
    icon: AlertTriangle,
    bg: "bg-[var(--color-decision-needs-review-bg)]",
    border: "border-[var(--color-decision-needs-review-border)]",
    text: "text-[var(--color-decision-needs-review)]",
  },
  ON_HOLD: {
    label: "On hold",
    icon: AlertCircle,
    bg: "bg-[var(--color-decision-on-hold-bg)]",
    border: "border-[var(--color-decision-on-hold-border)]",
    text: "text-[var(--color-decision-on-hold)]",
  },
  RECAPTURE: {
    label: "Recapture the image",
    icon: XCircle,
    bg: "bg-[var(--color-decision-recapture-bg)]",
    border: "border-[var(--color-decision-recapture-border)]",
    text: "text-[var(--color-decision-recapture)]",
  },
};

export function DecisionBanner({ outcome, children }: { outcome: string; children?: ReactNode }) {
  const cfg = DECISION_CFG[outcome] ?? {
    label: outcome,
    icon: Shield,
    bg: "bg-surface-sunken",
    border: "border-border",
    text: "text-foreground",
  };
  const Icon = cfg.icon;
  return (
    <motion.div
      initial={{ opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.18 }}
      className={`rounded-[var(--radius-lg)] border ${cfg.border} ${cfg.bg} px-5 py-4`}
    >
      <div className="flex items-center gap-3">
        <Icon className={`h-6 w-6 shrink-0 ${cfg.text}`} aria-hidden />
        <span className={`text-lg font-semibold ${cfg.text}`}>{cfg.label}</span>
      </div>
      {children && <div className={`mt-2 text-sm ${cfg.text}`}>{children}</div>}
    </motion.div>
  );
}

/* ════════════════════════════════════════════════════════════════
   TABS
   ════════════════════════════════════════════════════════════════ */
export function Tabs({ tabs, active, onChange }: { tabs: { key: string; label: string; count?: number }[]; active: string; onChange: (k: string) => void }) {
  return (
    <div className="flex flex-wrap gap-1 border-b border-border" role="tablist">
      {tabs.map((t) => (
        <button key={t.key} type="button" role="tab" aria-selected={t.key === active}
          onClick={() => onChange(t.key)}
          className={`px-4 py-2 text-sm font-medium transition-colors duration-[var(--transition-fast)] focus-ring rounded-t-[var(--radius-md)] cursor-pointer
            ${t.key === active
              ? "border-b-2 border-brand-600 text-brand-700 dark:border-brand-400 dark:text-brand-300"
              : "text-foreground-muted hover:text-foreground hover:bg-surface-sunken"}`}>
          {t.label}
          {t.count !== undefined && <span className="ml-1.5 text-xs opacity-75 font-tabular">({t.count})</span>}
        </button>
      ))}
    </div>
  );
}

/* ════════════════════════════════════════════════════════════════
   ACCORDION
   ════════════════════════════════════════════════════════════════ */
export function Accordion({ title, children, defaultOpen = false, right }:
  { title: string; children: ReactNode; defaultOpen?: boolean; right?: ReactNode }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="rounded-[var(--radius-md)] border border-border overflow-hidden">
      <button type="button" onClick={() => setOpen(!open)}
        className="flex w-full items-center gap-2 px-4 py-3 text-left text-sm font-medium text-foreground hover:bg-surface-sunken focus-ring transition-colors duration-[var(--transition-fast)] cursor-pointer"
        aria-expanded={open}>
        {open ? <ChevronDown className="h-4 w-4 text-foreground-muted shrink-0" /> : <ChevronRight className="h-4 w-4 text-foreground-muted shrink-0" />}
        <span className="flex-1">{title}</span>
        {right}
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: "auto" }}
            exit={{ opacity: 0, height: 0 }}
            transition={{ duration: 0.16 }}
            className="overflow-hidden border-t border-border-muted"
          >
            <div className="px-4 py-3">{children}</div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

/* ════════════════════════════════════════════════════════════════
   TOOLTIP (hover + focus)
   ════════════════════════════════════════════════════════════════ */
export function Tooltip({ content, children }: { content: string; children: ReactNode }) {
  const [show, setShow] = useState(false);
  return (
    <span className="relative inline-flex"
      onMouseEnter={() => setShow(true)} onMouseLeave={() => setShow(false)}
      onFocus={() => setShow(true)} onBlur={() => setShow(false)}>
      {children}
      {show && (
        <span role="tooltip" className="pointer-events-none absolute top-full right-0 z-50 mt-2 whitespace-nowrap rounded-[var(--radius-sm)] bg-neutral-900 px-2.5 py-1.5 text-xs text-white shadow-lg dark:bg-neutral-100 dark:text-neutral-900">
          {content}
        </span>
      )}
    </span>
  );
}

/* ════════════════════════════════════════════════════════════════
   DIALOG / DRAWER
   ════════════════════════════════════════════════════════════════ */
export function Dialog({ open, onClose, title, children, wide = false }:
  { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    if (!open) return;
    const handler = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [open, onClose]);

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.15 }}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4 backdrop-blur-xs"
          onClick={onClose}
        >
          <motion.div
            initial={{ opacity: 0, scale: 0.97, y: 6 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.97, y: 6 }}
            transition={{ duration: 0.16 }}
            className={`bg-surface-overlay border border-border rounded-[var(--radius-xl)] shadow-[var(--shadow-overlay)] p-6 max-h-[90vh] overflow-y-auto ${wide ? "w-full max-w-3xl" : "w-full max-w-md"}`}
            onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-label={title}
          >
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-semibold text-foreground">{title}</h3>
              <button type="button" onClick={onClose} className="text-foreground-muted hover:text-foreground focus-ring rounded-[var(--radius-sm)] p-1 cursor-pointer" aria-label="Close">
                <X className="h-5 w-5" />
              </button>
            </div>
            {children}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

export function Drawer({ open, onClose, title, children, wide = false }:
  { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    if (!open) return;
    const handler = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [open, onClose]);

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.15 }}
          className="fixed inset-0 z-50 flex justify-end bg-black/45 backdrop-blur-xs"
          onClick={onClose}
        >
          <motion.div
            initial={{ x: "100%" }}
            animate={{ x: 0 }}
            exit={{ x: "100%" }}
            transition={{ duration: 0.18, ease: "easeOut" }}
            className={`bg-surface-overlay border-l border-border w-full ${wide ? "max-w-4xl" : "max-w-md"} h-full overflow-y-auto shadow-[var(--shadow-overlay)] p-6`}
            onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-label={title}
          >
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-semibold text-foreground">{title}</h3>
              <button type="button" onClick={onClose} className="text-foreground-muted hover:text-foreground focus-ring rounded-[var(--radius-sm)] p-1 cursor-pointer" aria-label="Close">
                <X className="h-5 w-5" />
              </button>
            </div>
            {children}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

/* ════════════════════════════════════════════════════════════════
   SKELETON
   ════════════════════════════════════════════════════════════════ */
export function Skeleton({ className = "h-4 w-full" }: { className?: string }) {
  return <div className={`animate-pulse rounded-[var(--radius-sm)] bg-surface-sunken ${className}`} />;
}

export function SkeletonCard() {
  return (
    <Card>
      <div className="space-y-3">
        <Skeleton className="h-5 w-1/3" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-2/3" />
      </div>
    </Card>
  );
}

/* ════════════════════════════════════════════════════════════════
   EMPTY STATE
   ════════════════════════════════════════════════════════════════ */
export function EmptyState({ icon: Icon = Inbox, title, description, action }:
  { icon?: typeof Inbox; title: string; description?: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center py-12 text-center">
      <Icon className="h-12 w-12 text-foreground-subtle mb-4" aria-hidden />
      <h3 className="text-base font-semibold text-foreground">{title}</h3>
      {description && <p className="mt-1 text-sm text-foreground-muted max-w-sm">{description}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

/* ════════════════════════════════════════════════════════════════
   KBD
   ════════════════════════════════════════════════════════════════ */
export function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="inline-flex items-center rounded border border-border bg-surface-sunken px-1.5 py-0.5 text-[11px] font-medium text-foreground-muted font-mono">
      {children}
    </kbd>
  );
}

/* ════════════════════════════════════════════════════════════════
   ERROR BOX
   ════════════════════════════════════════════════════════════════ */
export function ErrorBox({ error }: { error: string | null }) {
  if (!error) return null;
  return (
    <div className="flex items-start gap-2 rounded-[var(--radius-md)] border border-[var(--color-outcome-fail-verified)] bg-[var(--color-outcome-fail-verified-bg)] px-4 py-3 text-sm text-[var(--color-outcome-fail-verified-text)]" role="alert">
      <XCircle className="h-4 w-4 mt-0.5 shrink-0" aria-hidden />
      <span>{error}</span>
    </div>
  );
}

/* ════════════════════════════════════════════════════════════════
   INPUT / SELECT
   ════════════════════════════════════════════════════════════════ */
export function Input(props: React.InputHTMLAttributes<HTMLInputElement> & { label?: string }) {
  const { label, className = "", ...rest } = props;
  const w = /\bw-/.test(className) ? "" : "w-full";
  const input = (
    <input {...rest}
      className={`${w} rounded-[var(--radius-md)] border border-border bg-surface-raised px-3 py-2 text-sm text-foreground placeholder:text-foreground-subtle focus-ring transition-colors ${className}`} />
  );
  return label ? <label className="block text-sm font-medium text-foreground">{label}<div className="mt-1">{input}</div></label> : input;
}

export function Select(props: React.SelectHTMLAttributes<HTMLSelectElement> & { label?: string }) {
  const { label, className = "", children, ...rest } = props;
  const w = /\bw-/.test(className) ? "" : "w-full";
  const sel = (
    <select {...rest}
      className={`${w} rounded-[var(--radius-md)] border border-border bg-surface-raised px-3 py-2 text-sm text-foreground focus-ring transition-colors ${className}`}>
      {children}
    </select>
  );
  return label ? <label className="block text-sm font-medium text-foreground">{label}<div className="mt-1">{sel}</div></label> : sel;
}

/* ════════════════════════════════════════════════════════════════
   SPINNER
   ════════════════════════════════════════════════════════════════ */
export function Spinner({ className = "h-5 w-5" }: { className?: string }) {
  return <Loader2 className={`animate-spin text-brand-600 dark:text-brand-400 ${className}`} aria-label="Loading" />;
}

/* ════════════════════════════════════════════════════════════════
   HEALTH DOT — green/amber indicator + tooltip
   ════════════════════════════════════════════════════════════════ */
export function HealthDot({ status, unavailable = [] }: { status: "healthy" | "degraded"; unavailable?: string[] }) {
  const label = status === "healthy"
    ? "All components ready"
    : `Unavailable: ${unavailable.length ? unavailable.join(", ") : "check /health"}`;
  return (
    <Tooltip content={label}>
      <span tabIndex={0} className="inline-flex items-center gap-1.5 rounded-full px-2 py-1 text-xs font-medium text-foreground-muted hover:bg-surface-sunken focus-ring cursor-default"
        aria-label={label}>
        <span className={`inline-block h-2.5 w-2.5 rounded-full ${status === "healthy" ? "bg-[var(--color-state-confident)]" : "bg-[var(--color-state-uncertain)]"}`} />
        <span className="hidden sm:inline">{status === "healthy" ? "System ready" : "Degraded"}</span>
      </span>
    </Tooltip>
  );
}

/* ════════════════════════════════════════════════════════════════
   HELPERS
   ════════════════════════════════════════════════════════════════ */
export const shortId = (id: string) => id.slice(0, 8);
