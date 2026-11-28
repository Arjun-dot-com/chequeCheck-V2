import { useCallback, useEffect, useState } from "react";
import { api, type ChequeResult, type ReviewEntry } from "../api";
import { Badge, Button, Card, EmptyState, ErrorBox, Input, Kbd, Select, shortId, Skeleton, SkeletonCard } from "../components/ui";
import ImageOverlay from "../components/ImageOverlay";
import { CheckerPanel } from "../components/ReviewForm";
import { rupees, DECISION_STYLE } from "../format";
import { Search, ArrowRight, ShieldCheck, ArrowUpDown, ExternalLink, X } from "lucide-react";

type QueueItem = Awaited<ReturnType<typeof api.checkerQueue>>[number];

export default function CheckerQueue() {
  const [rows, setRows] = useState<QueueItem[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [outcomeFilter, setOutcomeFilter] = useState<string>("all");
  const [sortKey, setSortKey] = useState<"age" | "amount">("age");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedCheque, setSelectedCheque] = useState<ChequeResult | null>(null);
  const [selectedHistory, setSelectedHistory] = useState<ReviewEntry[]>([]);
  const [loadingCheque, setLoadingCheque] = useState(false);

  const loadQueue = useCallback(() => {
    setLoading(true);
    api.checkerQueue().then((r) => { setRows(r); setLoading(false); }).catch((e) => { setErr(e.message); setLoading(false); });
  }, []);

  useEffect(() => { loadQueue(); }, [loadQueue]);

  useEffect(() => {
    if (!selectedId) { setSelectedCheque(null); setSelectedHistory([]); return; }
    setLoadingCheque(true);
    Promise.all([api.cheque(selectedId, 0), api.history(selectedId)])
      .then(([c, h]) => { setSelectedCheque(c); setSelectedHistory(h); setLoadingCheque(false); })
      .catch(() => { setSelectedCheque(null); setSelectedHistory([]); setLoadingCheque(false); });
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

  const outcomes = Array.from(new Set(rows.map((r) => r.proposed_outcome))).sort();

  const filtered = rows
    .filter((r) => outcomeFilter === "all" || r.proposed_outcome === outcomeFilter)
    .filter((r) => {
      if (!search) return true;
      const q = search.toLowerCase();
      const reason = String((r.proposal as { reason?: string }).reason ?? "").toLowerCase();
      return r.id.toLowerCase().includes(q) || r.proposed_outcome.toLowerCase().includes(q) || reason.includes(q);
    })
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
          <Input data-search-input placeholder="Search by ID, outcome, or reason…" className="pl-9 pr-10" value={search} onChange={(e) => setSearch(e.target.value)} />
          <span className="absolute right-2.5 top-1/2 -translate-y-1/2 pointer-events-none"><Kbd>/</Kbd></span>
        </div>

        <Select aria-label="Filter by proposed outcome" value={outcomeFilter} onChange={(e) => setOutcomeFilter(e.target.value)} className="w-auto min-w-[180px]">
          <option value="all">All proposals ({rows.length})</option>
          {outcomes.map((o) => (
            <option key={o} value={o}>{DECISION_STYLE[o]?.title ?? o}</option>
          ))}
        </Select>

        <Button variant="secondary" size="sm" onClick={() => setSortKey(sortKey === "age" ? "amount" : "age")}>
          <ArrowUpDown className="h-4 w-4" />
          Sort: {sortKey === "age" ? "Oldest first" : "Highest amount"}
        </Button>
      </div>

      <Card title={`Checker queue — proposals awaiting confirmation (${filtered.length})`}>
        <ErrorBox error={err} />
        {loading ? (
          <div className="space-y-3">
            <Skeleton className="h-5 w-full" />
            <Skeleton className="h-5 w-full" />
            <Skeleton className="h-5 w-2/3" />
          </div>
        ) : filtered.length === 0 ? (
          <EmptyState icon={ShieldCheck} title="No proposals waiting" description={search || outcomeFilter !== "all" ? "No matches for your current filters." : "All proposals have been checked."} />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-foreground-muted border-b border-border">
                  <th className="py-2.5 pr-3 font-medium">Cheque</th>
                  <th className="py-2.5 pr-3 font-medium">Proposed</th>
                  <th className="py-2.5 pr-3 font-medium">By</th>
                  <th className="py-2.5 pr-3 font-medium">Amount</th>
                  <th className="py-2.5 font-medium">Reviewer's reason</th>
                  <th className="py-2.5 w-24 text-right font-medium">Action</th>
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
                      <td className="py-2.5 pr-3">
                        <Badge className="bg-surface-sunken text-foreground font-semibold">
                          {DECISION_STYLE[r.proposed_outcome]?.title ?? r.proposed_outcome}
                        </Badge>
                      </td>
                      <td className="py-2.5 pr-3 text-foreground-muted">{r.proposed_by ?? "—"}</td>
                      <td className="py-2.5 pr-3 font-mono font-tabular">{rupees(r.amount_paise)}</td>
                      <td className="py-2.5 text-xs text-foreground-muted max-w-xs truncate">
                        {String((r.proposal as { reason?: string }).reason ?? "")}
                      </td>
                      <td className="py-2.5 text-right whitespace-nowrap">
                        <span className="inline-flex items-center gap-1 text-xs font-medium text-brand-700 dark:text-brand-400">
                          {isSelected ? "Close" : "Check"} <ArrowRight className="h-3.5 w-3.5" />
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

      {/* Side-by-side quick checker workspace */}
      {selectedId && (
        <div className="space-y-3 pt-2">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-foreground">
              Checking proposal for <span className="font-mono text-brand-700 dark:text-brand-400">{shortId(selectedId)}</span>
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
                <CheckerPanel r={selectedCheque} history={selectedHistory} onDone={() => { setSelectedId(null); loadQueue(); }} />
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
