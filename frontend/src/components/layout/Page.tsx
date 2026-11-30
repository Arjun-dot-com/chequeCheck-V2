import type { ReactNode } from "react";
import { Eye } from "lucide-react";
import { session } from "../../api";

export function PageContainer({ children, wide = false }: { children: ReactNode; wide?: boolean }) {
  return <div className={`mx-auto w-full ${wide ? "max-w-[1680px]" : "max-w-[1360px]"} px-4 py-6 sm:px-6 lg:px-8 lg:py-8`}>{children}</div>;
}

export function PageHeader({ title, description, eyebrow, actions, meta }: {
  title: ReactNode; description?: ReactNode; eyebrow?: ReactNode; actions?: ReactNode; meta?: ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0 max-w-3xl">
        {eyebrow && <p className="mb-1.5 text-xs font-semibold uppercase tracking-[0.08em] text-accent-text">{eyebrow}</p>}
        <h1 className="text-[26px] font-semibold leading-tight tracking-tight text-fg sm:text-[28px]">{title}</h1>
        {description && <p className="mt-1.5 text-[15px] text-fg-muted">{description}</p>}
        {meta && <div className="mt-3 flex flex-wrap items-center gap-2">{meta}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

/** Persistent read-only notice — rendered only for the auditor role. */
export function ReadOnlyBanner({ what = "this workspace" }: { what?: string }) {
  if (session.get()?.role !== "auditor") return null;
  return (
    <div className="mb-5 flex items-center gap-2.5 rounded-[10px] border border-info-line bg-info-bg px-4 py-2.5 text-sm text-info" role="note">
      <Eye className="h-4 w-4 shrink-0" aria-hidden />
      <span><strong className="font-semibold">Read-only access.</strong> <span className="text-fg-muted">You can examine {what}, but cannot change cheques, decisions, banking records or audit entries.</span></span>
    </div>
  );
}

export function greeting(): string {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}
