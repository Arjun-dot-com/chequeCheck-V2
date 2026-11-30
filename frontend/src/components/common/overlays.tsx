import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { AnimatePresence, motion } from "motion/react";
import { AlertTriangle, X, type LucideIcon } from "lucide-react";
import { Button, type ButtonVariant } from "./Button";

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** Escape to close, focus moved inside on open, Tab trapped, focus restored on close. */
function useDialogBehaviour(open: boolean, onClose: () => void, panel: React.RefObject<HTMLElement | null>) {
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    if (!open) return;
    const prev = document.activeElement as HTMLElement | null;
    const t = window.setTimeout(() => {
      const el = panel.current?.querySelector<HTMLElement>("[data-autofocus]") ?? panel.current?.querySelector<HTMLElement>(FOCUSABLE);
      el?.focus();
    }, 30);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.stopPropagation(); closeRef.current(); }
      if (e.key === "Tab" && panel.current) {
        const els = [...panel.current.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((x) => x.offsetParent !== null);
        if (!els.length) return;
        const first = els[0], last = els[els.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    };
    document.addEventListener("keydown", onKey);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.clearTimeout(t);
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
      prev?.focus?.();
    };
  }, [open, panel]);
}

export function Modal({ open, onClose, title, description, icon: Icon, children, footer, size = "md", dismissible = true }: {
  open: boolean; onClose: () => void; title: ReactNode; description?: ReactNode; icon?: LucideIcon; children?: ReactNode; footer?: ReactNode;
  size?: "sm" | "md" | "lg" | "xl"; dismissible?: boolean;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const tid = useId();
  useDialogBehaviour(open, dismissible ? onClose : () => {}, panel);
  const width = { sm: "max-w-md", md: "max-w-lg", lg: "max-w-2xl", xl: "max-w-4xl" }[size];
  return createPortal(
    <AnimatePresence>
      {open && (
        <motion.div className="fixed inset-0 z-[60] flex items-end justify-center p-0 sm:items-center sm:p-6"
          initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.16 }}>
          <div className="absolute inset-0 bg-[rgba(4,8,16,0.55)] backdrop-blur-[2px]" onClick={dismissible ? onClose : undefined} aria-hidden />
          <motion.div ref={panel} role="dialog" aria-modal="true" aria-labelledby={tid}
            initial={{ opacity: 0, y: 14, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 10, scale: 0.98 }}
            transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
            className={`relative flex max-h-[92vh] w-full ${width} flex-col overflow-hidden rounded-t-[16px] border border-line bg-elevated shadow-[var(--shadow-overlay)] sm:rounded-[16px]`}>
            <div className="flex items-start gap-3 px-6 pb-3 pt-5">
              {Icon && <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px] bg-accent-soft text-accent-text"><Icon className="h-[18px] w-[18px]" aria-hidden /></div>}
              <div className="min-w-0 flex-1">
                <h2 id={tid} className="text-lg font-semibold leading-7 text-fg">{title}</h2>
                {description && <p className="mt-0.5 text-sm text-fg-muted">{description}</p>}
              </div>
              {dismissible && (
                <button type="button" onClick={onClose} aria-label="Close dialog" className="btn btn-ghost btn-icon btn-sm -mr-2 -mt-1"><X className="h-[18px] w-[18px]" /></button>
              )}
            </div>
            {children && <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-5">{children}</div>}
            {footer && <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line-soft bg-surface/60 px-6 py-3.5 dark:bg-sunken/40">{footer}</div>}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>,
    document.body,
  );
}

/** Confirmation for consequential actions: states exactly what will happen before it happens. */
export function ConfirmDialog({ open, onClose, onConfirm, title, consequence, children, confirmLabel, confirmVariant = "primary", busy = false, icon = AlertTriangle, confirmDisabled = false }: {
  open: boolean; onClose: () => void; onConfirm: () => void; title: ReactNode; consequence: ReactNode; children?: ReactNode;
  confirmLabel: string; confirmVariant?: ButtonVariant; busy?: boolean; icon?: LucideIcon; confirmDisabled?: boolean;
}) {
  return (
    <Modal open={open} onClose={busy ? () => {} : onClose} title={title} icon={icon} dismissible={!busy}
      footer={<>
        <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button variant={confirmVariant} onClick={onConfirm} loading={busy} loadingText="Submitting…" disabled={confirmDisabled}>{confirmLabel}</Button>
      </>}>
      <div className="space-y-4 text-sm">
        <div className="rounded-[10px] border border-line bg-sunken px-4 py-3 text-fg">{consequence}</div>
        {children}
      </div>
    </Modal>
  );
}

export function Drawer({ open, onClose, title, description, children, footer, width = "max-w-xl" }: {
  open: boolean; onClose: () => void; title: ReactNode; description?: ReactNode; children: ReactNode; footer?: ReactNode; width?: string;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const tid = useId();
  useDialogBehaviour(open, onClose, panel);
  return createPortal(
    <AnimatePresence>
      {open && (
        <motion.div className="fixed inset-0 z-[60] flex justify-end" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.16 }}>
          <div className="absolute inset-0 bg-[rgba(4,8,16,0.5)]" onClick={onClose} aria-hidden />
          <motion.aside ref={panel} role="dialog" aria-modal="true" aria-labelledby={tid}
            initial={{ x: "100%" }} animate={{ x: 0 }} exit={{ x: "100%" }} transition={{ duration: 0.26, ease: [0.16, 1, 0.3, 1] }}
            className={`relative flex h-full w-full ${width} flex-col border-l border-line bg-elevated shadow-[var(--shadow-overlay)]`}>
            <div className="flex items-start gap-3 border-b border-line-soft px-6 py-4">
              <div className="min-w-0 flex-1">
                <h2 id={tid} className="text-lg font-semibold text-fg">{title}</h2>
                {description && <p className="mt-0.5 text-sm text-fg-muted">{description}</p>}
              </div>
              <button type="button" onClick={onClose} aria-label="Close panel" className="btn btn-ghost btn-icon btn-sm -mr-2"><X className="h-[18px] w-[18px]" /></button>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">{children}</div>
            {footer && <div className="flex justify-end gap-2 border-t border-line-soft px-6 py-3.5">{footer}</div>}
          </motion.aside>
        </motion.div>
      )}
    </AnimatePresence>,
    document.body,
  );
}

/** Dropdown menu anchored to a trigger. Arrow keys move focus; Escape/outside click closes. */
export function Menu({ trigger, children, align = "right", label }: {
  trigger: (props: { open: boolean; toggle: () => void; id: string }) => ReactNode; children: (close: () => void) => ReactNode;
  align?: "left" | "right"; label: string;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const id = useId();
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const items = [...(ref.current?.querySelectorAll<HTMLElement>('[role="menuitem"],[role="menuitemradio"]') ?? [])];
        const i = items.indexOf(document.activeElement as HTMLElement);
        items[(i + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length]?.focus();
      }
    };
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    window.setTimeout(() => ref.current?.querySelector<HTMLElement>('[role="menuitem"],[role="menuitemradio"]')?.focus(), 20);
    return () => { document.removeEventListener("mousedown", onDoc); document.removeEventListener("keydown", onKey); };
  }, [open]);
  return (
    <div ref={ref} className="relative">
      {trigger({ open, toggle: () => setOpen((o) => !o), id })}
      <AnimatePresence>
        {open && (
          <motion.div id={id} role="menu" aria-label={label}
            initial={{ opacity: 0, y: -6, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: -4, scale: 0.98 }}
            transition={{ duration: 0.14, ease: "easeOut" }}
            className={`absolute top-full z-[55] mt-2 min-w-[240px] origin-top-right overflow-hidden rounded-[12px] border border-line bg-elevated p-1.5 shadow-[var(--shadow-overlay)] ${align === "right" ? "right-0" : "left-0"}`}>
            {children(() => setOpen(false))}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

export function MenuItem({ icon: Icon, children, onSelect, danger = false, checked }: {
  icon?: LucideIcon; children: ReactNode; onSelect: () => void; danger?: boolean; checked?: boolean;
}) {
  return (
    <button type="button" role={checked === undefined ? "menuitem" : "menuitemradio"} aria-checked={checked}
      onClick={onSelect}
      className={`flex w-full items-center gap-2.5 rounded-[8px] px-2.5 py-2 text-left text-sm transition-colors focus:outline-none focus-visible:bg-accent-soft ${danger ? "text-danger hover:bg-danger-bg" : "text-fg hover:bg-accent-soft"}`}>
      {Icon && <Icon className="h-4 w-4 shrink-0 opacity-80" aria-hidden />}
      <span className="flex-1">{children}</span>
      {checked && <span className="h-1.5 w-1.5 rounded-full bg-accent" aria-hidden />}
    </button>
  );
}
