import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from "react";
import { AlertCircle, CheckCircle, Info, X, XCircle } from "lucide-react";

type ToastType = "success" | "error" | "info" | "warning";
interface Toast { id: number; type: ToastType; message: string }
interface ToastCtx { toast: (type: ToastType, message: string) => void }

const Ctx = createContext<ToastCtx>({ toast: () => {} });

const ICONS: Record<ToastType, typeof Info> = { info: Info, success: CheckCircle, error: XCircle, warning: AlertCircle };
const STYLES: Record<ToastType, string> = {
  info: "bg-brand-50 text-brand-800 border-brand-200 dark:bg-brand-900 dark:text-brand-200 dark:border-brand-700",
  success: "bg-[var(--color-state-confident-bg)] text-[var(--color-state-confident-text)] border-[var(--color-state-confident)]",
  error: "bg-[var(--color-outcome-fail-verified-bg)] text-[var(--color-outcome-fail-verified-text)] border-[var(--color-outcome-fail-verified)]",
  warning: "bg-[var(--color-state-uncertain-bg)] text-[var(--color-state-uncertain-text)] border-[var(--color-state-uncertain)]",
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const counter = useRef(0);

  const addToast = useCallback((type: ToastType, message: string) => {
    const id = ++counter.current;
    setToasts((t) => [...t, { id, type, message }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 5000);
  }, []);

  const dismiss = useCallback((id: number) => {
    setToasts((t) => t.filter((x) => x.id !== id));
  }, []);

  return (
    <Ctx.Provider value={{ toast: addToast }}>
      {children}
      {/* Toast container */}
      <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 pointer-events-none" role="log" aria-live="polite">
        {toasts.map((t) => {
          const Icon = ICONS[t.type];
          return (
            <div key={t.id}
              className={`pointer-events-auto flex items-start gap-2 rounded-lg border px-4 py-3 text-sm shadow-lg animate-in ${STYLES[t.type]}`}
              style={{ animation: "slideIn 200ms ease-out", maxWidth: 400 }}>
              <Icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
              <span className="flex-1">{t.message}</span>
              <button onClick={() => dismiss(t.id)} className="shrink-0 opacity-60 hover:opacity-100" aria-label="Dismiss">
                <X className="h-4 w-4" />
              </button>
            </div>
          );
        })}
      </div>
      <style>{`@keyframes slideIn { from { transform: translateX(100%); opacity: 0; } to { transform: translateX(0); opacity: 1; } }`}</style>
    </Ctx.Provider>
  );
}

export function useToast() { return useContext(Ctx); }
