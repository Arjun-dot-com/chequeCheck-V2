import type { ReactNode } from "react";

export function Card({ title, children, right }: { title?: string; children: ReactNode; right?: ReactNode }) {
  return (
    <section className="rounded-lg border border-slate-200 bg-white shadow-sm">
      {title && (
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-2">
          <h2 className="text-sm font-semibold text-slate-700">{title}</h2>
          {right}
        </div>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

export function Badge({ cls, children, title }: { cls: string; children: ReactNode; title?: string }) {
  return <span title={title} className={`inline-block rounded px-2 py-0.5 text-xs font-medium ${cls}`}>{children}</span>;
}

export function Button({ children, onClick, disabled, kind = "primary", type = "button" }:
  { children: ReactNode; onClick?: () => void; disabled?: boolean; kind?: "primary" | "secondary" | "danger"; type?: "button" | "submit" }) {
  const k = { primary: "bg-slate-900 text-white hover:bg-slate-700", secondary: "bg-white border border-slate-300 hover:bg-slate-50",
    danger: "bg-rose-700 text-white hover:bg-rose-600" }[kind];
  return <button type={type} onClick={onClick} disabled={disabled} className={`rounded px-3 py-1.5 text-sm disabled:opacity-50 ${k}`}>{children}</button>;
}

export function ErrorBox({ error }: { error: string | null }) {
  return error ? <div className="rounded border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800">{error}</div> : null;
}

export const shortId = (id: string) => id.slice(0, 8);
