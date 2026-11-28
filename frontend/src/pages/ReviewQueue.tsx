import { useCallback, useEffect, useState } from "react";
import { api, type ChequeResult } from "../api";
import { Badge, Button, Card, EmptyState, ErrorBox, Input, Kbd, Select, shortId, Skeleton, SkeletonCard } from "../components/ui";
import ImageOverlay from "../components/ImageOverlay";
import { ReviewForm } from "../components/ReviewForm";
import { rupees } from "../format";
import { Search, ArrowRight, ClipboardList, ArrowUpDown, ExternalLink, X } from "lucide-react";

type QueueItem = Awaited<ReturnType<typeof api.reviewQueue>>[number];

export default function ReviewQueue() {
  const [rows, setRows] = useState<QueueItem[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [ruleFilter, setRuleFilter] = useState<string>("all");
  const [sortKey, setSortKey] = useState<"age" | "amount">("age");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedCheque, setSelectedCheque] = useState<ChequeResult | null>(null);
  const [loadingCheque, setLoadingCheque] = useState(false);

  const loadQueue = useCallback(() => {
    setLoading(true);
    api.reviewQueue().then((r) => { setRows(r); setLoading(false); }).catch((e) => { setErr(e.message); setLoading(false); });
  }, []);

  useEffect(() => { loadQueue(); }, [loadQueue]);

  useEffect(() => {
    if (!selectedId) { setSelectedCheque(null); return; }
    setLoadingCheque(true);
    api.cheque(selectedId, 0)
      .then((c) => { setSelectedCheque(c); setLoadingCheque(false); })
      .catch(() => { setSelectedCheque(null); setLoadingCheque(false); });
  }, [selectedId]);

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName ?? "")) {
        e.preventDefault();
        document.querySelector<HTMLInputElement>("[data-search-input]")?.focus();
      }
      if (e.key === "Escape" && selectedId) setSelectedId(null);
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [selectedId]);

  const rules = Array.from(new Set(rows.map((r) => r.deciding_rule))).sort();

  const filtered = rows
    .filter((r) => ruleFilter === "all" || r.deciding_rule === ruleFilter)
    .filter((r) => !search || r.id.toLowerCase().includes(search.toLowerCase()) || r.deciding_rule.toLowerCase().includes(search.toLowerCase()) || r.reasons.some((x) => x.toLowerCase().includes(search.toLowerCase())))
    .sort((a, b) => {
      if (sortKey === "amount") return (b.amount_paise ?? 0) - (a.amount_paise ?? 0);
      return a.created_at.localeCompare(b.created_at);
    });

  return (
    <div className="space-y-4">
      {/* Controls */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[220px] max-w-sm">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-foreground-subtle" aria-hidden />
          <Input data-search-input placeholder="Search by ID, rule, or reason…" className="pl-9 pr-10" value={search} onChange={(e) => setSearch(e.target.value)} />
          <span className="absolute right-2.5 top-1/2 -translate-y-1/2 pointer-events-none"><Kbd>/</Kbd></span>
        </div>

        <Select aria-label="Filter by decision reason" value={ruleFilter} onChange={(e) => setRuleFilter(e.target.value)} className="w-auto min-w-[180px]">
          <option value="all">All decision rules ({rows.length})</option>
          {rules.map((rule) => (
            <option key={rule} value={rule}>{rule}</option>
          ))}
        </Select>

        <Button variant="secondary" size="sm" onClick={() => setSortKey(sortKey === "age" ? "amount" : "age")}>
          <ArrowUpDown className="h-4 w-4" />
          Sort: {sortKey === "age" ? "Oldest first" : "Highest amount"}
        </Button>
      </div>

      <Card title={`Review queue — flagged for review (${filtered.length})`}>
        <ErrorBox error={err} />
        {loading ? (
          <div className="space-y-3">
            <Skeleton className="h-5 w-full" />
            <Skeleton className="h-5 w-full" />
            <Skeleton className="h-5 w-2/3" />
          </div>
        ) : filtered.length === 0 ? (
          <EmptyState icon={ClipboardList} title="Nothing waiting for review" description={search || ruleFilter !== "all" ? "No matches for your current filters." : "All flagged cheques have been reviewed."} />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-foreground-muted border-b border-border">
                  <th className="py-2.5 pr-3 font-medium">Cheque</th>
                  <th className="py-2.5 pr-3 font-medium">Received</th>
                  <th className="py-2.5 pr-3 font-medium">Mode</th>
                  <th className="py-2.5 pr-3 font-medium">Amount (read)</th>
                  <th className="py-2.5 pr-3 font-medium">Rule</th>
                  <th className="py-2.5 font-medium">Reason</th>
                  <th className="py-2.5 w-28 text-right font-medium">Action</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((r) => {
                  const isSelected = selectedId === r.id;
                  return (
                    <tr key={r.id}
                      onClick={() => setSelectedId(isSelected ? null : r.id)}
                      className={`border-t border-border-muted hover:bg-surface-sunken transition-colors group cursor-pointer ${isSelected ? "bg-brand-50/50 dark:bg-brand-950/40" : ""}`}>
                      <td className="py-2.5 pr-3">
                        <a className="font-mono text-sm text-brand-700 dark:text-brand-400 hover:underline font-medium"
                          href={`#/cheque/${r.id}`} onClick={(e) => e.stopPropagation()}>
                          {shortId(r.id)}
                        </a>
                      </td>
                      <td className="py-2.5 pr-3 text-foreground-muted whitespace-nowrap font-tabular">{r.created_at.replace("T", " ").slice(0, 19)}</td>
                      <td className="py-2.5 pr-3"><Badge className="bg-surface-sunken text-foreground-muted">{r.mode}</Badge></td>
                      <td className="py-2.5 pr-3 font-mono font-tabular">{rupees(r.amount_paise)}</td>
                      <td className="py-2.5 pr-3 font-mono text-xs text-foreground">{r.deciding_rule}</td>
                      <td className="py-2.5 text-xs text-foreground-muted max-w-xs truncate">{r.reasons.join(" · ")}</td>
                      <td className="py-2.5 text-right whitespace-nowrap">
                        <span className="inline-flex items-center gap-1 text-xs font-medium text-brand-700 dark:text-brand-400">
                          {isSelected ? "Close" : "Review"} <ArrowRight className="h-3.5 w-3.5" />
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {/* Side-by-side quick review workspace */}
      {selectedId && (
        <div className="space-y-3 pt-2">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-foreground">
              Reviewing cheque <span className="font-mono text-brand-700 dark:text-brand-400">{shortId(selectedId)}</span>
            </h2>
            <div className="flex items-center gap-2">
              <a href={`#/cheque/${selectedId}`} className="inline-flex items-center gap-1 text-xs font-medium text-brand-700 dark:text-brand-400 hover:underline">
                Open full cheque page <ExternalLink className="h-3.5 w-3.5" />
              </a>
              <Button variant="ghost" size="sm" onClick={() => setSelectedId(null)} aria-label="Close workspace">
                <X className="h-4 w-4" />
              </Button>
            </div>
          </div>

          {loadingCheque || !selectedCheque ? (
            <div className="grid gap-6 lg:grid-cols-2"><SkeletonCard /><SkeletonCard /></div>
          ) : (
            <div className="grid gap-6 lg:grid-cols-12 items-start">
              <div className="lg:col-span-6">
                <Card title="Cheque image">
                  <ImageOverlay result={selectedCheque} />
                </Card>
              </div>
              <div className="lg:col-span-6">
                <ReviewForm r={selectedCheque} onDone={() => { setSelectedId(null); loadQueue(); }} />
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
