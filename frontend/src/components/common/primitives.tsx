import { useEffect, useId, useRef, useState, type HTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";
import { AnimatePresence, motion } from "motion/react";
import { AlertTriangle, Check, CheckCircle2, Copy, Info, Inbox, Loader2, XCircle, type LucideIcon } from "lucide-react";
import type { Tone } from "../../format";
import { useToast } from "../../context/ToastContext";

/* ── Card ─────────────────────────────────────────────────────────── */
export function Card({ title, subtitle, icon: Icon, actions, children, className = "", bodyClassName = "p-5", interactive = false, ...rest }:
  Omit<HTMLAttributes<HTMLElement>, "title"> & {
    title?: ReactNode; subtitle?: ReactNode; icon?: LucideIcon; actions?: ReactNode; bodyClassName?: string; interactive?: boolean;
  }) {
  return (
    <section className={`card ${interactive ? "card-interactive" : ""} ${className}`} {...rest}>
      {(title || actions) && (
        <header className="flex flex-wrap items-start justify-between gap-3 border-b border-line-soft px-5 py-3.5">
          <div className="flex min-w-0 items-start gap-2.5">
            {Icon && <Icon className="mt-0.5 h-[18px] w-[18px] shrink-0 text-accent-text" aria-hidden />}
            <div className="min-w-0">
              {title && <h2 className="text-[15px] font-semibold leading-6 text-fg">{title}</h2>}
              {subtitle && <p className="text-[13px] leading-5 text-fg-muted">{subtitle}</p>}
            </div>
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={bodyClassName}>{children}</div>
    </section>
  );
}

/* ── Badge ────────────────────────────────────────────────────────── */
const TONE_CLS: Record<Tone, string> = {
  success: "bg-success-bg text-success border-success-line",
  warning: "bg-warning-bg text-warning border-warning-line",
  danger: "bg-danger-bg text-danger border-danger-line",
  info: "bg-info-bg text-info border-info-line",
  neutral: "bg-neutral-bg text-neutral border-neutral-line",
  violet: "bg-violet-bg text-violet border-violet-line",
  accent: "bg-accent-soft text-accent-text border-transparent",
};
export const toneText: Record<Tone, string> = {
  success: "text-success", warning: "text-warning", danger: "text-danger", info: "text-info",
  neutral: "text-neutral", violet: "text-violet", accent: "text-accent-text",
};

export function Badge({ tone = "neutral", icon: Icon, children, className = "", dashed = false, ...rest }:
  HTMLAttributes<HTMLSpanElement> & { tone?: Tone; icon?: LucideIcon; dashed?: boolean }) {
  return (
    <span {...rest}
      className={`inline-flex max-w-full items-center gap-1 whitespace-nowrap rounded-[6px] border px-2 py-[3px] text-xs font-medium leading-4 ${TONE_CLS[tone]} ${dashed ? "border-dashed" : ""} ${className}`}>
      {Icon && <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden />}
      <span className="truncate">{children}</span>
    </span>
  );
}

/* ── Form controls ────────────────────────────────────────────────── */
function FieldWrap({ id, label, hint, error, required, children }: { id: string; label?: ReactNode; hint?: ReactNode; error?: string | null; required?: boolean; children: ReactNode }) {
  return (
    <div className="space-y-1.5">
      {label && (
        <label htmlFor={id} className="block text-[13px] font-medium text-fg">
          {label}{required && <span className="ml-0.5 text-danger" aria-hidden>*</span>}
        </label>
      )}
      {children}
      {error ? <p id={`${id}-err`} className="flex items-center gap-1 text-xs text-danger"><XCircle className="h-3.5 w-3.5" aria-hidden />{error}</p>
        : hint ? <p id={`${id}-hint`} className="text-xs text-fg-muted">{hint}</p> : null}
    </div>
  );
}

type Extra = { label?: ReactNode; hint?: ReactNode; error?: string | null; leading?: ReactNode; trailing?: ReactNode };

export function TextInput({ label, hint, error, leading, trailing, className = "", id, required, ...rest }: InputHTMLAttributes<HTMLInputElement> & Extra) {
  const auto = useId();
  const fid = id ?? auto;
  return (
    <FieldWrap id={fid} label={label} hint={hint} error={error} required={required}>
      <div className="relative">
        {leading && <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-fg-subtle">{leading}</span>}
        <input id={fid} required={required} aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${fid}-err` : hint ? `${fid}-hint` : undefined}
          className={`input ${leading ? "pl-9" : ""} ${trailing ? "pr-10" : ""} ${className}`} {...rest} />
        {trailing && <span className="absolute right-2 top-1/2 -translate-y-1/2">{trailing}</span>}
      </div>
    </FieldWrap>
  );
}

/** Open the browser's native calendar when the date field itself is clicked (not only its small icon).
 * showPicker() is missing in older browsers and throws outside a user gesture; then the native behaviour stays as is. */
export function openDatePicker(el: HTMLInputElement) {
  try { (el as HTMLInputElement & { showPicker?: () => void }).showPicker?.(); } catch { /* native fallback */ }
}

/** Calendar date picker. Value is always "YYYY-MM-DD" (or "" when empty) — a plain string, so there is no timezone shift. */
export function DateInput({ onClick, ...rest }: Omit<InputHTMLAttributes<HTMLInputElement>, "type"> & Extra) {
  return <TextInput type="date" {...rest} onClick={(e) => { onClick?.(e); if (!e.defaultPrevented) openDatePicker(e.currentTarget); }} />;
}

export function SelectInput({ label, hint, error, className = "", id, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement> & Extra) {
  const auto = useId();
  const fid = id ?? auto;
  return (
    <FieldWrap id={fid} label={label} hint={hint} error={error}>
      <select id={fid} aria-invalid={error ? true : undefined} className={`input ${className}`} {...rest}>{children}</select>
    </FieldWrap>
  );
}

export function TextArea({ label, hint, error, className = "", id, required, ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement> & Extra) {
  const auto = useId();
  const fid = id ?? auto;
  return (
    <FieldWrap id={fid} label={label} hint={hint} error={error} required={required}>
      <textarea id={fid} required={required} aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${fid}-err` : hint ? `${fid}-hint` : undefined}
        className={`input min-h-[84px] resize-y leading-relaxed ${className}`} {...rest} />
    </FieldWrap>
  );
}

/* ── Segmented control (radio group) ─────────────────────────────── */
export function Segmented<T extends string>({ value, onChange, options, label, size = "md" }:
  { value: T; onChange: (v: T) => void; options: { value: T; label: ReactNode; icon?: LucideIcon }[]; label: string; size?: "sm" | "md" }) {
  const gid = useId();
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-[10px] border border-line bg-sunken p-1">
      {options.map((o) => {
        const active = o.value === value;
        const Icon = o.icon;
        return (
          <button key={o.value} type="button" role="radio" aria-checked={active} onClick={() => onChange(o.value)}
            className={`relative flex items-center gap-1.5 rounded-[7px] font-medium transition-colors ${size === "sm" ? "px-2.5 py-1 text-xs" : "px-3.5 py-1.5 text-sm"} ${active ? "text-fg" : "text-fg-muted hover:text-fg"}`}>
            {active && <motion.span layoutId={`seg-${gid}`} className="absolute inset-0 rounded-[7px] border border-line bg-surface shadow-[var(--shadow-card)] dark:bg-elevated" transition={{ type: "spring", stiffness: 500, damping: 38 }} />}
            {Icon && <Icon className="relative h-4 w-4" aria-hidden />}
            <span className="relative">{o.label}</span>
          </button>
        );
      })}
    </div>
  );
}

/* ── Tabs (animated indicator) ───────────────────────────────────── */
export function Tabs({ tabs, active, onChange, label }:
  { tabs: { key: string; label: ReactNode; count?: number; icon?: LucideIcon }[]; active: string; onChange: (k: string) => void; label: string }) {
  const gid = useId();
  return (
    <div role="tablist" aria-label={label} className="flex gap-1 overflow-x-auto border-b border-line">
      {tabs.map((t) => {
        const on = t.key === active;
        const Icon = t.icon;
        return (
          <button key={t.key} type="button" role="tab" aria-selected={on} id={`tab-${t.key}`} onClick={() => onChange(t.key)}
            className={`relative flex shrink-0 items-center gap-1.5 px-3.5 py-2.5 text-sm font-medium transition-colors ${on ? "text-fg" : "text-fg-muted hover:text-fg"}`}>
            {Icon && <Icon className="h-4 w-4" aria-hidden />}
            {t.label}
            {t.count !== undefined && <span className={`tabular rounded-full px-1.5 text-[11px] ${on ? "bg-accent-soft text-accent-text" : "bg-sunken text-fg-muted"}`}>{t.count}</span>}
            {on && <motion.span layoutId={`tab-${gid}`} className="absolute inset-x-2 -bottom-px h-0.5 rounded-full bg-accent" transition={{ type: "spring", stiffness: 500, damping: 40 }} />}
          </button>
        );
      })}
    </div>
  );
}

/* ── Feedback ─────────────────────────────────────────────────────── */
export function Skeleton({ className = "h-4 w-full" }: { className?: string }) {
  return <div className={`skeleton ${className}`} aria-hidden />;
}
export function SkeletonRows({ rows = 5 }: { rows?: number }) {
  return (
    <div className="space-y-3 p-5" role="status" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center gap-4">
          <Skeleton className="h-4 w-20" /><Skeleton className="h-4 flex-1" /><Skeleton className="h-4 w-24" /><Skeleton className="h-5 w-20 rounded-full" />
        </div>
      ))}
    </div>
  );
}

export function Spinner({ className = "h-5 w-5", label = "Loading" }: { className?: string; label?: string }) {
  return <Loader2 className={`animate-spin text-accent ${className}`} role="status" aria-label={label} />;
}

export function EmptyState({ icon: Icon = Inbox, title, description, action, compact = false }:
  { icon?: LucideIcon; title: string; description?: ReactNode; action?: ReactNode; compact?: boolean }) {
  return (
    <div className={`flex flex-col items-center justify-center text-center ${compact ? "py-8" : "py-14"} px-6`}>
      <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-[12px] border border-line bg-sunken">
        <Icon className="h-6 w-6 text-fg-subtle" aria-hidden />
      </div>
      <h3 className="text-[15px] font-semibold text-fg">{title}</h3>
      {description && <p className="mt-1 max-w-md text-sm text-fg-muted">{description}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

const ALERT_ICON: Record<"info" | "success" | "warning" | "danger", LucideIcon> = { info: Info, success: CheckCircle2, warning: AlertTriangle, danger: XCircle };
/** Persistent inline message — used for critical errors instead of short-lived toasts. */
export function InlineAlert({ tone = "info", title, children, action, className = "" }:
  { tone?: "info" | "success" | "warning" | "danger"; title?: ReactNode; children?: ReactNode; action?: ReactNode; className?: string }) {
  const Icon = ALERT_ICON[tone];
  return (
    <div role={tone === "danger" ? "alert" : "status"}
      className={`flex items-start gap-3 rounded-[10px] border px-4 py-3 text-sm ${TONE_CLS[tone]} ${className}`}>
      <Icon className="mt-0.5 h-[18px] w-[18px] shrink-0" aria-hidden />
      <div className="min-w-0 flex-1">
        {title && <p className="font-semibold">{title}</p>}
        {children && <div className={`${title ? "mt-0.5" : ""} text-fg-muted [&_strong]:text-fg`}>{children}</div>}
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}

export function Kbd({ children }: { children: ReactNode }) { return <kbd className="kbd">{children}</kbd>; }

/* ── Tooltip ─────────────────────────────────────────────────────── */
export function Tooltip({ content, children, side = "bottom" }: { content: ReactNode; children: ReactNode; side?: "top" | "bottom" }) {
  const [open, setOpen] = useState(false);
  const t = useRef<number | undefined>(undefined);
  const id = useId();
  const show = () => { window.clearTimeout(t.current); t.current = window.setTimeout(() => setOpen(true), 280); };
  const hide = () => { window.clearTimeout(t.current); setOpen(false); };
  useEffect(() => () => window.clearTimeout(t.current), []);
  return (
    <span className="relative inline-flex" onMouseEnter={show} onMouseLeave={hide} onFocus={show} onBlur={hide}
      onKeyDown={(e) => { if (e.key === "Escape") hide(); }} aria-describedby={open ? id : undefined}>
      {children}
      <AnimatePresence>
        {open && (
          <motion.span id={id} role="tooltip" initial={{ opacity: 0, y: side === "top" ? 4 : -4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}
            transition={{ duration: 0.12 }}
            className={`pointer-events-none absolute left-1/2 z-[80] w-max max-w-[260px] -translate-x-1/2 rounded-[7px] border border-line bg-elevated px-2.5 py-1.5 text-xs font-medium text-fg shadow-[var(--shadow-overlay)] ${side === "top" ? "bottom-full mb-2" : "top-full mt-2"}`}>
            {content}
          </motion.span>
        )}
      </AnimatePresence>
    </span>
  );
}

/* ── Copy to clipboard ───────────────────────────────────────────── */
export function CopyButton({ value, label = "Copy", className = "" }: { value: string; label?: string; className?: string }) {
  const [done, setDone] = useState(false);
  const { toast } = useToast();
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setDone(true);
      window.setTimeout(() => setDone(false), 1400);
    } catch { toast("error", "Could not copy", "Your browser blocked clipboard access."); }
  }
  return (
    <Tooltip content={done ? "Copied" : label}>
      <button type="button" onClick={copy} aria-label={label}
        className={`inline-flex h-7 w-7 items-center justify-center rounded-[6px] text-fg-subtle transition-colors hover:bg-accent-soft hover:text-fg ${className}`}>
        <AnimatePresence mode="wait" initial={false}>
          {done ? (
            <motion.span key="ok" initial={{ scale: 0.6, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ opacity: 0 }}><Check className="h-3.5 w-3.5 text-success" /></motion.span>
          ) : (
            <motion.span key="cp" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}><Copy className="h-3.5 w-3.5" /></motion.span>
          )}
        </AnimatePresence>
      </button>
    </Tooltip>
  );
}

/* ── Key/value list ──────────────────────────────────────────────── */
export function KeyValue({ items, cols = 2 }: { items: { k: ReactNode; v: ReactNode; mono?: boolean }[]; cols?: 1 | 2 | 3 }) {
  const grid = cols === 1 ? "" : cols === 2 ? "sm:grid-cols-2" : "sm:grid-cols-2 lg:grid-cols-3";
  return (
    <dl className={`grid gap-x-6 gap-y-3 ${grid}`}>
      {items.map((it, i) => (
        <div key={i} className="min-w-0">
          <dt className="text-xs font-medium uppercase tracking-wide text-fg-subtle">{it.k}</dt>
          <dd className={`mt-0.5 break-words text-sm text-fg ${it.mono ? "font-mono tabular" : ""}`}>{it.v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function SectionLabel({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <h3 className={`text-xs font-semibold uppercase tracking-[0.06em] text-fg-subtle ${className}`}>{children}</h3>;
}
