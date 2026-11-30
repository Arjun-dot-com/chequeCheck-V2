import { useEffect, useMemo, useState } from "react";
import { ClipboardCheck, RefreshCw, Undo2 } from "lucide-react";
import { api, type ChequeResult, type ReviewQueueItem } from "../api";
import { REVIEW_CATEGORY_LABEL, cleanReason, reviewCategories, rupees, ruleName, shortId, timeAgo, type ReviewCategory } from "../format";
import { useAsync, useDebounced } from "../hooks/useAsync";
import { navigate, setQuery, useRoute } from "../lib/router";
import { PageContainer, PageHeader } from "../components/layout/Page";
import { Badge, Card } from "../components/common/primitives";
import { Button } from "../components/common/Button";
import { DataTable, FilterChips, SearchInput } from "../components/display/DataTable";
import { ModeBadge } from "../components/display/StatusBadge";

type Cat = ReviewCategory | "all";
const CATS: Cat[] = ["all", "low_confidence", "amount_mismatch", "signature", "positive_pay", "not_checked", "risk", "other"];

/** Fetch details for queue items (bounded) to show payee and the number of non-confident fields. */
function useDetails(items: ReviewQueueItem[] | null) {
  const [map, setMap] = useState<Record<string, ChequeResult>>({});
  useEffect(() => {
    if (!items) return;
    let alive = true;
    const todo = items.slice(0, 60).map((i) => i.id);
    (async () => {
      const queue = [...todo];
      await Promise.all(Array.from({ length: 5 }, async () => {
        while (queue.length) {
          const id = queue.shift()!;
          try { const r = await api.cheque(id, 0); if (alive) setMap((m) => ({ ...m, [id]: r })); } catch { /* keep row without details */ }
        }
      }));
    })();
    return () => { alive = false; };
  }, [items]);
  return map;
}

export default function ReviewQueuePage() {
  const route = useRoute();
  const q = useAsync(() => api.reviewQueue(), []);
  const details = useDetails(q.data);
  const [search, setSearch] = useState("");
  const term = useDebounced(search.trim().toLowerCase());
  const cat = (route.query.get("cat") as Cat) || "all";
  const highlight = route.query.get("id");

  const withCats = useMemo(() => (q.data ?? []).map((i) => ({ ...i, cats: reviewCategories(i.deciding_rule, i.reasons) })), [q.data]);
  const counts = useMemo(() => Object.fromEntries(CATS.map((c) => [c, c === "all" ? withCats.length : withCats.filter((i) => i.cats.includes(c as ReviewCategory)).length])), [withCats]);
  const rows = q.data ? withCats
    .filter((i) => cat === "all" || i.cats.includes(cat))
    .filter((i) => {
      if (!term) return true;
      const payee = details[i.id]?.fields.payee?.value;
      return i.id.toLowerCase().includes(term) || shortId(i.id).toLowerCase().includes(term) || i.deciding_rule.toLowerCase().includes(term)
        || i.reasons.some((x) => x.toLowerCase().includes(term)) || (typeof payee === "string" && payee.toLowerCase().includes(term));
    }) : null;

  return (
    <PageContainer wide>
      <PageHeader eyebrow="Receiver workspace" title="Review queue"
        description="Cheques the system could not decide safely. Open one to examine the image, correct readings and propose a decision."
        actions={<Button variant="secondary" icon={RefreshCw} onClick={q.reload} loading={q.loading && !!q.data}>Refresh</Button>} />
      <Card bodyClassName="">
        <div className="flex flex-col gap-3 border-b border-line-soft p-4 xl:flex-row xl:items-center">
          <FilterChips label="Review reason" value={cat} onChange={(c) => setQuery({ cat: c === "all" ? null : c })}
            options={CATS.filter((c) => c === "all" || counts[c] > 0).map((c) => ({ value: c, label: c === "all" ? "All" : REVIEW_CATEGORY_LABEL[c], count: q.data ? counts[c] : undefined }))} />
          <div className="flex flex-1 xl:justify-end"><SearchInput value={search} onChange={setSearch} placeholder="ID, payee, rule or reason…" label="Search review queue" /></div>
        </div>
        <DataTable caption="Review queue" rows={rows} loading={q.loading} error={q.error} onRetry={q.reload} rowKey={(r) => r.id}
          selectedKey={highlight} onRowClick={(r) => navigate(`/cheque/${r.id}`)} pageSize={15}
          initialSort={{ key: "age", dir: "asc" }}
          columns={[
            { key: "id", header: "Cheque", sort: (r) => r.id, render: (r) => (
              <div><span className="font-mono text-[13px] font-semibold text-accent-text">{shortId(r.id)}</span>
                {r.stage === "IN_REVIEW" && <Badge tone="warning" icon={Undo2} className="ml-2">Returned</Badge>}</div>
            ) },
            { key: "age", header: "Submitted", sort: (r) => r.created_at, render: (r) => <span className="whitespace-nowrap text-fg-muted">{timeAgo(r.created_at)}</span> },
            { key: "amount", header: "Amount", align: "right", sort: (r) => r.amount_paise, render: (r) => <span className="tabular font-mono">{rupees(r.amount_paise)}</span> },
            { key: "payee", header: "Payee", hideBelow: "lg", render: (r) => {
              const v = details[r.id]?.fields.payee?.value;
              return details[r.id] ? <span className="block max-w-[180px] truncate">{typeof v === "string" && v ? v : <span className="text-fg-subtle">not read</span>}</span> : <span className="text-fg-subtle">…</span>;
            } },
            { key: "mode", header: "Mode", hideBelow: "xl", sort: (r) => r.mode, render: (r) => <ModeBadge mode={r.mode} /> },
            { key: "reason", header: "Reason for review", render: (r) => (
              <div className="max-w-[420px]">
                <div className="flex flex-wrap gap-1">{r.cats.map((c) => <Badge key={c} tone="warning">{REVIEW_CATEGORY_LABEL[c]}</Badge>)}</div>
                <p className="mt-1 truncate text-xs text-fg-muted" title={r.reasons.join("\n")}>{r.reasons[0] ? cleanReason(r.reasons[0]).text : ruleName(r.deciding_rule)}</p>
              </div>
            ) },
            { key: "unc", header: "Uncertain fields", align: "right", hideBelow: "md",
              sort: (r) => details[r.id] ? Object.values(details[r.id].fields).filter((f) => f.state !== "confident").length : null,
              render: (r) => {
                if (!details[r.id]) return <span className="text-fg-subtle">…</span>;
                const n = Object.values(details[r.id].fields).filter((f) => f.state !== "confident").length;
                return <Badge tone={n ? "warning" : "success"}>{n}</Badge>;
              } },
            { key: "go", header: "", align: "right", render: () => <span className="text-[13px] font-medium text-accent-text">Review →</span> },
          ]}
          empty={{ icon: ClipboardCheck, title: cat !== "all" || term ? "No matching cheques" : "The review queue is clear",
            description: cat !== "all" || term ? "Adjust the reason filter or search." : "Nothing currently needs human review." }} />
      </Card>
      <p className="mt-2 text-xs text-fg-subtle">Reasons are grouped from each item's deciding rule and the first reasons returned by GET /review-queue. Priority is not provided by the backend, so the queue is ordered oldest first.</p>
    </PageContainer>
  );
}
