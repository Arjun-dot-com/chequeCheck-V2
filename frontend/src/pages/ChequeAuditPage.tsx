import { useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { ChevronDown, ExternalLink, ScrollText } from "lucide-react";
import { api } from "../api";
import { dateTime, shortId } from "../format";
import { useAsync } from "../hooks/useAsync";
import { navigate } from "../lib/router";
import { PageContainer, PageHeader, ReadOnlyBanner } from "../components/layout/Page";
import { Badge, Card, EmptyState, InlineAlert, Skeleton } from "../components/common/primitives";
import { Button } from "../components/common/Button";
import { FilterChips } from "../components/display/DataTable";
import { ChainBadge, HashValue, actionIcon, actionLabel } from "../components/display/AuditBits";

/** Per-cheque forensic timeline (GET /cheques/{id}/audit) — the sequence of every action on one cheque. */
export default function ChequeAuditPage({ id }: { id: string }) {
  const q = useAsync(() => api.audit(id), [id]);
  const [kind, setKind] = useState("all");
  const [open, setOpen] = useState<Set<number>>(new Set());
  const events = q.data?.events ?? [];
  const shown = events.filter((e) => kind === "all" || (kind === "human" ? !["system", "api"].includes(e.actor) : e.action === "cheque.stage" ? kind === "stage" : kind === "decision" && e.action !== "cheque.stage" && ["system", "api"].includes(e.actor)));
  const chain = q.data?.chain;
  const toggle = (n: number) => setOpen((s) => { const x = new Set(s); if (x.has(n)) x.delete(n); else x.add(n); return x; });

  return (
    <PageContainer>
      <PageHeader eyebrow="Audit trail" title={<>Cheque <span className="font-mono text-accent-text">{shortId(id)}</span></>}
        description="Every recorded event for this cheque, oldest first."
        meta={chain && <ChainBadge ok={chain.ok} detail={chain.detail} firstBad={chain.first_bad_row} />}
        actions={<Button variant="secondary" icon={ExternalLink} onClick={() => navigate(`/cheque/${id}`)}>Open cheque</Button>} />
      <ReadOnlyBanner what="this audit trail" />
      {q.error && <InlineAlert tone="danger" title="Audit trail unavailable">{q.error}</InlineAlert>}
      {chain && !chain.ok && <InlineAlert tone="danger" className="mb-5" title="Integrity warning">{chain.detail}. Events from row {chain.first_bad_row} onwards cannot be trusted.</InlineAlert>}
      <Card bodyClassName="p-5">
        <div className="mb-5"><FilterChips label="Event kind" value={kind} onChange={setKind} options={[
          { value: "all", label: "All", count: events.length },
          { value: "human", label: "Human actions", count: events.filter((e) => !["system", "api"].includes(e.actor)).length },
          { value: "stage", label: "Pipeline stages", count: events.filter((e) => e.action === "cheque.stage").length },
          { value: "decision", label: "System decisions & replays", count: events.filter((e) => e.action !== "cheque.stage" && ["system", "api"].includes(e.actor)).length },
        ]} /></div>
        {q.loading ? <Skeleton className="h-64" /> : !shown.length ? <EmptyState icon={ScrollText} title="No events" /> : (
          <ol className="relative space-y-3 pl-10">
            <span className="absolute bottom-3 left-[15px] top-3 w-px bg-line" aria-hidden />
            {shown.map((e) => {
              const Icon = actionIcon(e.action);
              const human = !["system", "api"].includes(e.actor);
              const bad = chain && !chain.ok && chain.first_bad_row !== null && e.id >= chain.first_bad_row;
              const isOpen = open.has(e.id);
              return (
                <li key={e.id} className="relative">
                  <span className={`absolute -left-10 top-2 flex h-[30px] w-[30px] items-center justify-center rounded-full ring-4 ring-surface ${bad ? "bg-danger text-white" : human ? "bg-accent text-on-accent" : "bg-sunken text-fg-muted border border-line"}`}>
                    <Icon className="h-3.5 w-3.5" aria-hidden />
                  </span>
                  <div className={`rounded-[10px] border ${bad ? "border-danger-line" : "border-line"} bg-surface`}>
                    <button type="button" onClick={() => toggle(e.id)} aria-expanded={isOpen} className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5 text-left">
                      <span className="text-sm font-semibold text-fg">{actionLabel(e.action)}</span>
                      {e.action === "cheque.stage" && typeof (e.payload as { stage?: string })?.stage === "string" && <Badge tone="neutral" className="font-mono">{(e.payload as { stage: string }).stage}</Badge>}
                      <span className="text-xs text-fg-muted">{e.actor} · {dateTime(e.at)}</span>
                      <span className="ml-auto font-mono text-[11px] text-fg-subtle">#{e.id}</span>
                      <ChevronDown className={`h-4 w-4 text-fg-subtle transition-transform ${isOpen ? "rotate-180" : ""}`} />
                    </button>
                    <AnimatePresence initial={false}>
                      {isOpen && (
                        <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden">
                          <div className="space-y-2 border-t border-line-soft px-4 py-3">
                            <pre className="max-h-72 overflow-auto rounded-[8px] bg-sunken p-3 font-mono text-xs text-fg">{JSON.stringify(e.payload, null, 2)}</pre>
                            <div className="grid gap-1 text-xs sm:grid-cols-2">
                              <div><span className="text-fg-subtle">prev </span><HashValue value={e.prev_hash} label="previous hash" /></div>
                              <div><span className="text-fg-subtle">hash </span><HashValue value={e.hash} label="hash" /></div>
                            </div>
                          </div>
                        </motion.div>
                      )}
                    </AnimatePresence>
                  </div>
                </li>
              );
            })}
          </ol>
        )}
      </Card>
    </PageContainer>
  );
}
