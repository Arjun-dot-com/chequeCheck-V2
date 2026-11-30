import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight, Search, X } from "lucide-react";
import { EmptyState, SkeletonRows, InlineAlert } from "../common/primitives";
import type { LucideIcon } from "lucide-react";

export interface Column<T> {
  key: string;
  header: ReactNode;
  render: (row: T) => ReactNode;
  /** Provide to make the column sortable. */
  sort?: (row: T) => string | number | null;
  align?: "left" | "right" | "center";
  className?: string;
  /** Hide below this breakpoint to keep tables readable on small screens. */
  hideBelow?: "sm" | "md" | "lg" | "xl";
}

const HIDE: Record<string, string> = { sm: "hidden sm:table-cell", md: "hidden md:table-cell", lg: "hidden lg:table-cell", xl: "hidden xl:table-cell" };

export function DataTable<T>({ rows, columns, rowKey, onRowClick, selectedKey, loading, error, empty, pageSize = 12, initialSort, caption, onRetry }: {
  rows: T[] | null; columns: Column<T>[]; rowKey: (r: T) => string; onRowClick?: (r: T) => void; selectedKey?: string | null;
  loading?: boolean; error?: string | null; empty?: { icon?: LucideIcon; title: string; description?: ReactNode; action?: ReactNode };
  pageSize?: number; initialSort?: { key: string; dir: "asc" | "desc" }; caption: string; onRetry?: () => void;
}) {
  const [sort, setSort] = useState(initialSort ?? null);
  const [page, setPage] = useState(0);

  const sorted = useMemo(() => {
    if (!rows) return [];
    if (!sort) return rows;
    const col = columns.find((c) => c.key === sort.key);
    if (!col?.sort) return rows;
    const s = col.sort;
    return [...rows].sort((a, b) => {
      const x = s(a), y = s(b);
      if (x === y) return 0;
      if (x === null) return 1;
      if (y === null) return -1;
      const r = x < y ? -1 : 1;
      return sort.dir === "asc" ? r : -r;
    });
  }, [rows, sort, columns]);

  const pages = Math.max(1, Math.ceil(sorted.length / pageSize));
  useEffect(() => { if (page >= pages) setPage(0); }, [pages, page]);
  const view = sorted.slice(page * pageSize, page * pageSize + pageSize);

  if (error && !rows) return <div className="p-5"><InlineAlert tone="danger" title="Could not load this list" action={onRetry && <button className="btn btn-secondary btn-sm" onClick={onRetry}>Retry</button>}>{error}</InlineAlert></div>;
  if (loading && !rows) return <SkeletonRows />;
  if (!sorted.length && empty) return <EmptyState {...empty} />;

  const toggle = (key: string) => setSort((s) => (s?.key === key ? (s.dir === "asc" ? { key, dir: "desc" } : null) : { key, dir: "asc" }));

  return (
    <div>
      <div className="max-h-[68vh] overflow-auto">
        <table className="dt">
          <caption className="sr-only">{caption}</caption>
          <thead>
            <tr>
              {columns.map((c) => {
                const active = sort?.key === c.key;
                const Icon = !active ? ArrowUpDown : sort!.dir === "asc" ? ArrowUp : ArrowDown;
                return (
                  <th key={c.key} scope="col" className={`${c.align === "right" ? "text-right" : ""} ${c.hideBelow ? HIDE[c.hideBelow] : ""} ${c.className ?? ""}`}
                    aria-sort={active ? (sort!.dir === "asc" ? "ascending" : "descending") : undefined}>
                    {c.sort ? (
                      <button type="button" onClick={() => toggle(c.key)} className={`inline-flex items-center gap-1 uppercase hover:text-fg ${active ? "text-fg" : ""}`}>
                        {c.header}<Icon className={`h-3 w-3 ${active ? "" : "opacity-40"}`} aria-hidden />
                      </button>
                    ) : c.header}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {view.map((r) => {
              const k = rowKey(r);
              return (
                <tr key={k} className={`${onRowClick ? "dt-click" : ""} ${selectedKey === k ? "dt-selected" : ""}`}
                  onClick={onRowClick ? () => onRowClick(r) : undefined}
                  onKeyDown={onRowClick ? (e) => { if (e.key === "Enter") onRowClick(r); } : undefined}
                  tabIndex={onRowClick ? 0 : undefined} aria-selected={selectedKey === k || undefined}>
                  {columns.map((c) => (
                    <td key={c.key} className={`${c.align === "right" ? "text-right" : c.align === "center" ? "text-center" : ""} ${c.hideBelow ? HIDE[c.hideBelow] : ""} ${c.className ?? ""}`}>
                      {c.render(r)}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {sorted.length > pageSize && (
        <nav className="flex items-center justify-between gap-3 border-t border-line-soft px-4 py-2.5 text-[13px] text-fg-muted" aria-label="Pagination">
          <span className="tabular">{page * pageSize + 1}–{Math.min(sorted.length, (page + 1) * pageSize)} of {sorted.length}</span>
          <div className="flex items-center gap-1">
            <button type="button" className="btn btn-ghost btn-icon btn-sm" disabled={page === 0} onClick={() => setPage((p) => p - 1)} aria-label="Previous page"><ChevronLeft className="h-4 w-4" /></button>
            <span className="tabular px-2">Page {page + 1} / {pages}</span>
            <button type="button" className="btn btn-ghost btn-icon btn-sm" disabled={page >= pages - 1} onClick={() => setPage((p) => p + 1)} aria-label="Next page"><ChevronRight className="h-4 w-4" /></button>
          </div>
        </nav>
      )}
    </div>
  );
}

/** Search field that filters as you type (callers debounce when filtering is expensive). Press "/" to focus. */
export function SearchInput({ value, onChange, placeholder = "Search…", label = "Search", className = "" }:
  { value: string; onChange: (v: string) => void; placeholder?: string; label?: string; className?: string }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (document.activeElement?.tagName ?? "").toUpperCase();
      if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(tag)) {
        e.preventDefault();
        document.querySelector<HTMLInputElement>("[data-page-search]")?.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  return (
    <div className={`relative min-w-[200px] flex-1 sm:max-w-xs ${className}`}>
      <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-fg-subtle" aria-hidden />
      <input data-page-search type="search" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder}
        className="input pl-9 pr-9 [&::-webkit-search-cancel-button]:hidden" />
      {value ? (
        <button type="button" onClick={() => onChange("")} aria-label="Clear search"
          className="absolute right-2 top-1/2 flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded text-fg-subtle hover:text-fg"><X className="h-3.5 w-3.5" /></button>
      ) : <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2"><kbd className="kbd">/</kbd></span>}
    </div>
  );
}

/** Toggleable filter chips with counts. */
export function FilterChips<T extends string>({ options, value, onChange, label }:
  { options: { value: T; label: string; count?: number }[]; value: T; onChange: (v: T) => void; label: string }) {
  return (
    <div role="radiogroup" aria-label={label} className="flex flex-wrap gap-1.5">
      {options.map((o) => {
        const on = o.value === value;
        return (
          <button key={o.value} type="button" role="radio" aria-checked={on} onClick={() => onChange(o.value)}
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[13px] font-medium transition-all duration-150 ${on ? "border-accent bg-accent text-on-accent shadow-sm" : "border-line bg-surface text-fg-muted hover:border-accent/50 hover:text-fg"}`}>
            {o.label}
            {o.count !== undefined && <span className={`tabular rounded-full px-1.5 text-[11px] ${on ? "bg-white/20" : "bg-sunken"}`}>{o.count}</span>}
          </button>
        );
      })}
    </div>
  );
}
