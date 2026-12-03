import { useMemo, useState } from "react";
import { ExternalLink, FileSearch, RefreshCw, ScrollText, X } from "lucide-react";
import { api, type AuditRow } from "../api";
import { ROLE_LABEL, dateTime, shortId } from "../format";
import { useAsync, useDebounced } from "../hooks/useAsync";
import { navigate } from "../lib/router";
import { PageContainer, PageHeader, ReadOnlyBanner } from "../components/layout/Page";
import { Badge, Card, InlineAlert, DateInput, KeyValue, SelectInput, Skeleton } from "../components/common/primitives";
import { Button } from "../components/common/Button";
import { Drawer } from "../components/common/overlays";
import { DataTable, SearchInput } from "../components/display/DataTable";
import { ChainBadge, HashValue, actionIcon, actionLabel } from "../components/display/AuditBits";
import { Person } from "../components/display/Person";

const who = (r: AuditRow) => r.actor_detail?.name ?? (r.actor_detail?.attribution === "system" ? "System" : r.actor);

function EventDrawer({ row, onClose }: { row: AuditRow | null; onClose: () => void }) {
  const cid = row?.entity.startsWith("cheque:") ? row.entity.slice(7) : null;
  // The global log omits payload/prev_hash; the per-cheque endpoint has them.
  const detail = useAsync(() => (cid ? api.audit(cid) : Promise.resolve(null)), [cid]);
  const ev = detail.data?.events.find((e) => e.id === row?.id);
  const chain = detail.data?.chain;
  const afterBreak = chain && !chain.ok && chain.first_bad_row !== null && row && row.id >= chain.first_bad_row;
  return (
    <Drawer open={!!row} onClose={onClose} title={row ? `Event #${row.id}` : ""} description={row ? actionLabel(row.action) : undefined}
      footer={cid ? <Button variant="secondary" icon={FileSearch} onClick={() => navigate(`/audit/${cid}`)}>Full cheque timeline</Button> : undefined}>
      {row && (
        <div className="space-y-5">
          <KeyValue cols={2} items={[
            { k: "Event ID", v: `#${row.id}`, mono: true },
            { k: "Timestamp", v: dateTime(row.at) },
            { k: "Person", v: row.actor_detail ? <Person a={row.actor_detail} /> : row.actor },
            { k: "User ID", v: row.actor_detail?.user_id ? <span className="font-mono text-xs">{row.actor_detail.user_id}</span> : "not recorded" },
            { k: "Action", v: <span className="font-mono">{row.action}</span> },
            { k: "Entity", v: <span className="font-mono">{row.entity}</span> },
            { k: "Cheque", v: cid ? <a className="text-accent-text hover:underline" href={`#/cheque/${cid}`}>{shortId(cid)} <ExternalLink className="inline h-3 w-3" /></a> : "—" },
          ]} />
          <div className="space-y-2 rounded-[10px] border border-line bg-sunken/50 p-3.5">
            <p className="text-xs font-semibold uppercase tracking-wide text-fg-subtle">Hash chain</p>
            <div className="text-sm"><span className="text-fg-muted">Current hash </span><HashValue value={row.hash} label="hash" /></div>
            {detail.loading ? <Skeleton className="h-4 w-2/3" /> : ev ? (
              <div className="text-sm"><span className="text-fg-muted">Previous hash </span><HashValue value={ev.prev_hash} label="previous hash" /></div>
            ) : <p className="text-xs text-fg-subtle">Previous hash is only exposed for cheque-scoped events.</p>}
            {chain && <div className="pt-1"><ChainBadge ok={chain.ok} detail={chain.detail} firstBad={chain.first_bad_row} /></div>}
            {afterBreak && <InlineAlert tone="danger">This event is at or after the first broken row — its integrity cannot be confirmed.</InlineAlert>}
            <p className="text-xs text-fg-subtle">Verification is computed by the server (hash = SHA-256 of previous hash + canonical event). The browser does not recompute it.</p>
          </div>
          {ev && (ev.before !== null && ev.before !== undefined || ev.after !== null && ev.after !== undefined) && (
            <div className="grid gap-3 sm:grid-cols-2">
              <div><p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-fg-subtle">Before</p>
                <pre className="max-h-48 overflow-auto rounded-[10px] border border-line bg-sunken p-3 font-mono text-xs text-fg">{JSON.stringify(ev.before ?? null, null, 2)}</pre></div>
              <div><p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-fg-subtle">After</p>
                <pre className="max-h-48 overflow-auto rounded-[10px] border border-line bg-sunken p-3 font-mono text-xs text-fg">{JSON.stringify(ev.after ?? null, null, 2)}</pre></div>
            </div>
          )}
          {ev && (
            <div>
              <p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-fg-subtle">Event details</p>
              <pre className="max-h-80 overflow-auto rounded-[10px] border border-line bg-sunken p-3 font-mono text-xs leading-relaxed text-fg">{JSON.stringify(ev.payload, null, 2)}</pre>
            </div>
          )}
        </div>
      )}
    </Drawer>
  );
}

export default function AuditLogPage() {
  const q = useAsync(() => api.auditLog(1000), []);
  const health = useAsync(() => api.health(), []);
  const [search, setSearch] = useState("");
  const [actor, setActor] = useState("all");
  const [action, setAction] = useState("all");
  const [type, setType] = useState("all");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [open, setOpen] = useState<AuditRow | null>(null);
  const term = useDebounced(search.trim().toLowerCase());
  const all = q.data ?? [];
  const actors = useMemo(() => [...new Set(all.map(who))].sort(), [all]);
  const actions = useMemo(() => [...new Set(all.map((r) => r.action))].sort(), [all]);
  const types = useMemo(() => [...new Set(all.map((r) => r.action.split(".")[0]))].sort(), [all]);
  const filtered = q.data ? all.filter((r) =>
    (actor === "all" || who(r) === actor) && (action === "all" || r.action === action) && (type === "all" || r.action.startsWith(type + ".")) &&
    (!from || r.at.slice(0, 10) >= from) && (!to || r.at.slice(0, 10) <= to) &&
    (!term || r.entity.toLowerCase().includes(term) || String(r.id) === term || r.hash.startsWith(term))) : null;
  const active = actor !== "all" || action !== "all" || type !== "all" || from || to || term;
  const clear = () => { setActor("all"); setAction("all"); setType("all"); setFrom(""); setTo(""); setSearch(""); };
  const chain = health.data?.audit_chain;

  return (
    <PageContainer wide>
      <PageHeader eyebrow="Traceability" title="Audit log" description="Append-only, hash-chained record of every stage, decision and human action."
        meta={chain && <ChainBadge ok={chain.ok} detail={chain.detail} />}
        actions={<Button variant="secondary" icon={RefreshCw} onClick={() => { q.reload(); health.reload(); }} loading={q.loading && !!q.data}>Refresh</Button>} />
      <ReadOnlyBanner what="the audit log" />
      <Card bodyClassName="">
        <div className="grid gap-3 border-b border-line-soft p-4 sm:grid-cols-2 lg:grid-cols-7">
          <div className="sm:col-span-2"><SearchInput className="!max-w-none" value={search} onChange={setSearch} placeholder="Cheque ID, event #, hash…" label="Search audit log" /></div>
          <SelectInput aria-label="Event type" value={type} onChange={(e) => setType(e.target.value)}><option value="all">All event types</option>{types.map((t) => <option key={t} value={t}>{t}</option>)}</SelectInput>
          <SelectInput aria-label="Action" value={action} onChange={(e) => setAction(e.target.value)}><option value="all">All actions</option>{actions.map((a) => <option key={a} value={a}>{actionLabel(a)}</option>)}</SelectInput>
          <SelectInput aria-label="Actor" value={actor} onChange={(e) => setActor(e.target.value)}><option value="all">All actors</option>{actors.map((a) => <option key={a} value={a}>{a}</option>)}</SelectInput>
          <div className="grid min-w-0 grid-cols-2 items-center gap-2 lg:col-span-2">
            <DateInput className="text-[13px]" aria-label="From date" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} />
            <DateInput className="text-[13px]" aria-label="To date" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} />
          </div>
        </div>
        {active && (
          <div className="flex items-center gap-2 border-b border-line-soft px-4 py-2 text-[13px] text-fg-muted">
            Showing <span className="tabular font-semibold text-fg">{filtered?.length ?? 0}</span> of {all.length} events
            <Button size="sm" variant="ghost" icon={X} onClick={clear}>Clear filters</Button>
          </div>
        )}
        <DataTable caption="Audit events" rows={filtered} loading={q.loading} error={q.error} onRetry={q.reload} rowKey={(r) => String(r.id)}
          onRowClick={setOpen} selectedKey={open ? String(open.id) : null} pageSize={20} initialSort={{ key: "id", dir: "desc" }}
          columns={[
            { key: "id", header: "Event", sort: (r) => r.id, render: (r) => <span className="tabular font-mono text-xs text-fg-muted">#{r.id}</span> },
            { key: "at", header: "Timestamp", sort: (r) => r.at, render: (r) => <span className="tabular whitespace-nowrap">{dateTime(r.at)}</span> },
            { key: "actor", header: "Person", sort: (r) => who(r), render: (r) => r.actor_detail ? <Person a={r.actor_detail} compact /> : <Badge tone="neutral">{r.actor}</Badge> },
            { key: "role", header: "Role at the time", hideBelow: "lg", render: (r) => <span className="text-xs text-fg-muted">{r.actor_detail?.role ? ((ROLE_LABEL as Record<string, string>)[r.actor_detail.role] ?? r.actor_detail.role) : (r.actor_detail?.attribution === "system" ? "—" : "not recorded")}</span> },
            { key: "action", header: "Action", sort: (r) => r.action, render: (r) => { const I = actionIcon(r.action); return <span className="flex items-center gap-1.5 whitespace-nowrap"><I className="h-4 w-4 text-fg-muted" />{actionLabel(r.action)}</span>; } },
            { key: "entity", header: "Cheque", hideBelow: "md", render: (r) => r.entity.startsWith("cheque:") ? <span className="font-mono text-xs text-accent-text">{shortId(r.entity.slice(7))}</span> : <span className="font-mono text-xs">{r.entity}</span> },
            { key: "hash", header: "Hash", hideBelow: "lg", render: (r) => <span className="font-mono text-xs text-fg-subtle">{r.hash.slice(0, 14)}…</span> },
          ]}
          empty={{ icon: ScrollText, title: active ? "No events match these filters" : "No audit events yet", action: active ? <Button variant="secondary" onClick={clear}>Clear filters</Button> : undefined }} />
      </Card>
      <p className="mt-2 text-xs text-fg-subtle">Shows the newest {all.length} events (server limit 1000). Select an event for its full details.</p>
      <EventDrawer row={open} onClose={() => setOpen(null)} />
    </PageContainer>
  );
}
