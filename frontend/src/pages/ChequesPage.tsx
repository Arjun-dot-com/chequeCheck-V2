import { useMemo, useState } from "react";
import { FileText, RefreshCw, Upload } from "lucide-react";
import { can, type Session } from "../api";
import { ROLE_LABEL, shortId } from "../format";
import { useDebounced } from "../hooks/useAsync";
import { useChequeSummaries, type ChequeSummary } from "../hooks/useChequeSummaries";
import { navigate, setQuery } from "../lib/router";
import { PageContainer, PageHeader, ReadOnlyBanner } from "../components/layout/Page";
import { Card, InlineAlert, SelectInput } from "../components/common/primitives";
import { Button } from "../components/common/Button";
import { DataTable, FilterChips, SearchInput } from "../components/display/DataTable";
import { chequeCol } from "../components/display/chequeColumns";
import { ScopeNote } from "./dashboards/shared";

type View = "all" | "processing" | "attention" | "returned" | "awaiting" | "final" | "checked" | "rejected";
const VIEWS: { value: View; label: string; match: (r: ChequeSummary) => boolean; title: string; desc: string }[] = [
  { value: "all", label: "All", match: () => true, title: "All cheques", desc: "Every cheque on record, newest first." },
  { value: "processing", label: "Processing", match: (r) => r.status === "processing", title: "Processing", desc: "Cheques currently moving through the validation pipeline." },
  { value: "attention", label: "Needs review", match: (r) => r.status === "needs_review", title: "Needs review", desc: "System decision was Needs review and no human outcome yet." },
  { value: "returned", label: "Returned", match: (r) => r.status === "returned", title: "Returned for revision", desc: "A checker sent the receiver's proposal back. These are also in the review queue." },
  { value: "awaiting", label: "Awaiting checker", match: (r) => r.status === "awaiting_checker", title: "Awaiting checker", desc: "Receiver proposals waiting for an independent checker." },
  { value: "checked", label: "Checked", match: (r) => r.stage === "CHECKED", title: "Checked history", desc: "Proposals confirmed by a checker." },
  { value: "final", label: "Human-finalised", match: (r) => !!r.final_outcome, title: "Decision records", desc: "Cheques with a human-confirmed final outcome (receiver, or receiver + checker)." },
  { value: "rejected", label: "Rejected / hold", match: (r) => ["rejected", "on_hold", "recapture", "failed"].includes(r.status), title: "Rejected, on hold or recapture", desc: "Cheques that did not proceed." },
];

export default function ChequesPage({ s, view }: { s: Session; view: string | null }) {
  const q = useChequeSummaries({ enrich: 80 });
  const [search, setSearch] = useState("");
  const [mode, setMode] = useState("all");
  const term = useDebounced(search.trim().toLowerCase());
  const v = VIEWS.find((x) => x.value === view) ?? VIEWS[0];

  const counts = useMemo(() => Object.fromEntries(VIEWS.map((x) => [x.value, (q.rows ?? []).filter(x.match).length])), [q.rows]);
  const rows = useMemo(() => q.rows?.filter((r) => v.match(r))
    .filter((r) => mode === "all" || r.mode === mode)
    .filter((r) => !term || r.id.toLowerCase().includes(term) || shortId(r.id).toLowerCase().includes(term) || (r.payee ?? "").toLowerCase().includes(term)) ?? null,
  [q.rows, v, mode, term]);

  const columns = s.role === "auditor" || v.value === "final" || v.value === "checked"
    ? [chequeCol.id, chequeCol.submitted, chequeCol.amount, chequeCol.system, chequeCol.final, chequeCol.finalBy, chequeCol.status]
    : s.role === "uploader"
      ? [chequeCol.id, chequeCol.submitted, chequeCol.mode, chequeCol.status, chequeCol.updated]
      : [chequeCol.id, chequeCol.submitted, chequeCol.mode, chequeCol.amount, chequeCol.payee, chequeCol.rule, chequeCol.status];

  return (
    <PageContainer>
      <PageHeader eyebrow={s.role === "uploader" ? "Submissions" : "Records"} title={v.title} description={v.desc}
        actions={<>
          <Button variant="secondary" icon={RefreshCw} onClick={q.reload} loading={q.loading}>Refresh</Button>
          {can.upload(s.role) && <Button icon={Upload} onClick={() => navigate("/upload")}>Upload cheque</Button>}
        </>} />
      {s.role === "auditor" && <ReadOnlyBanner what="cheque records" />}
      {s.role === "uploader" && (
        <InlineAlert tone="info" className="mb-5">
          The API's cheque list is not filtered by submitter, so this shows recent cheques from all {ROLE_LABEL.uploader.toLowerCase()}s. Access is still controlled by the server.
        </InlineAlert>
      )}

      <Card bodyClassName="">
        <div className="flex flex-col gap-3 border-b border-line-soft p-4 lg:flex-row lg:items-center">
          <FilterChips label="Status" value={v.value} onChange={(x) => setQuery({ view: x === "all" ? null : x })}
            options={VIEWS.map((x) => ({ value: x.value, label: x.label, count: q.rows ? counts[x.value] : undefined }))} />
          <div className="flex flex-1 flex-wrap items-center gap-2 lg:justify-end">
            <SearchInput value={search} onChange={setSearch} placeholder="Cheque ID or payee…" label="Search cheques" />
            <div className="w-44"><SelectInput aria-label="Processing mode" value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="all">All modes</option><option value="presenting">Presenting bank</option><option value="paying">Paying bank</option>
            </SelectInput></div>
          </div>
        </div>
        <DataTable caption={v.title} rows={rows} loading={q.loading} error={q.error} onRetry={q.reload} rowKey={(r) => r.id}
          onRowClick={(r) => navigate(`/cheque/${r.id}`)} columns={columns} pageSize={15}
          empty={{ icon: FileText, title: term || mode !== "all" ? "No cheques match your filters" : "Nothing here yet",
            description: term || mode !== "all" ? "Try a different search or clear the mode filter." : v.desc,
            action: term || mode !== "all" ? <Button variant="secondary" onClick={() => { setSearch(""); setMode("all"); }}>Clear filters</Button> : undefined }} />
      </Card>
      {q.rows && <ScopeNote total={q.rows.length} enrich={q.enrich} enriching={q.enriching} />}
    </PageContainer>
  );
}
