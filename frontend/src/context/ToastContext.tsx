import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from "react";
import { AnimatePresence, motion } from "motion/react";
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from "lucide-react";

export type ToastType = "success" | "error" | "info" | "warning";
interface ToastItem { id: number; type: ToastType; title: string; message?: string }
interface ToastCtx { toast: (type: ToastType, title: string, message?: string) => void }

const Ctx = createContext<ToastCtx>({ toast: () => {} });

const ICON = { info: Info, success: CheckCircle2, error: XCircle, warning: AlertTriangle } as const;
const TONE: Record<ToastType, string> = {
  info: "text-info", success: "text-success", error: "text-danger", warning: "text-warning",
};
const BAR: Record<ToastType, string> = {
  info: "bg-info", success: "bg-success", error: "bg-danger", warning: "bg-warning",
};
/** Errors stay longer: they usually need reading. */
const DURATION: Record<ToastType, number> = { info: 4500, success: 4500, warning: 7000, error: 9000 };

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const n = useRef(0);

  const dismiss = useCallback((id: number) => setItems((t) => t.filter((x) => x.id !== id)), []);
  const toast = useCallback((type: ToastType, title: string, message?: string) => {
    const id = ++n.current;
    setItems((t) => [...t.slice(-3), { id, type, title, message }]);
    window.setTimeout(() => dismiss(id), DURATION[type]);
  }, [dismiss]);

  return (
    <Ctx.Provider value={{ toast }}>
      {children}
      {/* Bottom-right, above content but clear of primary page actions; polite live region for screen readers. */}
      <div className="pointer-events-none fixed bottom-4 right-4 z-[70] flex w-[min(380px,calc(100vw-2rem))] flex-col gap-2"
        role="region" aria-label="Notifications" aria-live="polite">
        <AnimatePresence initial={false}>
          {items.map((t) => {
            const Icon = ICON[t.type];
            return (
              <motion.div key={t.id} layout
                initial={{ opacity: 0, y: 16, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, x: 40, transition: { duration: 0.16 } }} transition={{ duration: 0.22, ease: "easeOut" }}
                role={t.type === "error" ? "alert" : "status"}
                className="pointer-events-auto relative flex items-start gap-3 overflow-hidden rounded-[var(--radius-lg)] border border-line bg-elevated py-3 pl-4 pr-3 shadow-[var(--shadow-overlay)]">
                <span className={`absolute inset-y-0 left-0 w-1 ${BAR[t.type]}`} aria-hidden />
                <Icon className={`mt-0.5 h-[18px] w-[18px] shrink-0 ${TONE[t.type]}`} aria-hidden />
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-semibold text-fg">{t.title}</p>
                  {t.message && <p className="mt-0.5 text-[13px] leading-snug text-fg-muted break-words">{t.message}</p>}
                </div>
                <button type="button" onClick={() => dismiss(t.id)} aria-label="Dismiss notification"
                  className="btn btn-ghost btn-icon btn-sm -mr-1 -mt-1 shrink-0">
                  <X className="h-4 w-4" />
                </button>
              </motion.div>
            );
          })}
        </AnimatePresence>
      </div>
    </Ctx.Provider>
  );
}

export const useToast = () => useContext(Ctx);
