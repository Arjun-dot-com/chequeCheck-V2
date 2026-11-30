// GET /cheques returns only {id, created_at, mode, stage, final_outcome}. Dashboards and tables also need the
// system decision, amount and payee, which only GET /cheques/{id} provides. This hook enriches the most recent
// rows with bounded concurrency and caches results per (id, stage, final_outcome) so revisits are instant.
// Every number shown on a dashboard is computed from these real responses.
import { useEffect, useState } from "react";
import { api, type ChequeListItem, type ChequeResult } from "../api";
import { statusFromList, type ChequeStatus } from "../format";

export interface ChequeSummary extends ChequeListItem {
  status: ChequeStatus;
  systemOutcome: string | null;
  decidingRule: string | null;
  reasons: string[];
  amountPaise: number | null;
  payee: string | null;
  riskBand: string | null;
  uncertainFields: number;
  proposed: string | null;
  finalBy: string | null;
  finalAt: string | null;
  checks: ChequeResult["checks"];
  /** Raw extracted account number — always render through fieldValue(), which masks it. */
  account: string | null;
  enriched: boolean;
}

const cache = new Map<string, { key: string; result: ChequeResult }>();
const keyOf = (r: ChequeListItem) => `${r.stage}|${r.final_outcome ?? ""}`;

function amountOf(r: ChequeResult): number | null {
  for (const f of ["amount_figures", "amount_words"]) {
    const x = r.fields[f];
    if (x && typeof x.value === "number" && (x.state === "confident" || x.state === "uncertain")) return x.value;
  }
  return null;
}

export function summarise(row: ChequeListItem, r: ChequeResult | null): ChequeSummary {
  const payee = r?.fields.payee?.value;
  return {
    ...row,
    status: statusFromList(row, r?.decision?.outcome ?? null),
    systemOutcome: r?.decision?.outcome ?? null,
    decidingRule: r?.decision?.deciding_rule ?? null,
    reasons: r?.decision?.reasons ?? [],
    amountPaise: r ? amountOf(r) : null,
    payee: typeof payee === "string" && payee ? payee : null,
    riskBand: r?.risk?.band ?? null,
    uncertainFields: r ? Object.values(r.fields).filter((f) => f.state !== "confident").length : 0,
    proposed: r?.review.proposed_outcome ?? null,
    finalBy: r?.review.final_by ?? null,
    finalAt: r?.review.final_at ?? null,
    checks: r?.checks ?? [],
    account: r && typeof r.fields.account_number?.value === "string" ? (r.fields.account_number.value as string) : null,
    enriched: !!r,
  };
}

async function pool<T>(items: T[], n: number, fn: (t: T) => Promise<void>) {
  const queue = [...items];
  await Promise.all(Array.from({ length: Math.min(n, queue.length) }, async () => {
    while (queue.length) { const it = queue.shift()!; await fn(it); }
  }));
}

/** `enrich` = how many of the newest rows to resolve with the detail call. */
export function useChequeSummaries(opts: { limit?: number; enrich?: number } = {}) {
  const { limit = 200, enrich = 60 } = opts;
  const [rows, setRows] = useState<ChequeSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [enriching, setEnriching] = useState(false);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const list = await api.list(limit);
        if (!alive) return;
        const initial = list.map((row) => {
          const c = cache.get(row.id);
          return summarise(row, c && c.key === keyOf(row) ? c.result : null);
        });
        setRows(initial);
        setError(null);
        const todo = list.slice(0, enrich).filter((row) => {
          const c = cache.get(row.id);
          return !(c && c.key === keyOf(row)) && row.stage !== "FAILED";
        });
        if (!todo.length) return;
        setEnriching(true);
        await pool(todo, 6, async (row) => {
          try {
            const r = await api.cheque(row.id, 0);
            cache.set(row.id, { key: keyOf(row), result: r });
            if (alive) setRows((cur) => cur?.map((x) => (x.id === row.id ? summarise(row, r) : x)) ?? cur);
          } catch { /* leave row un-enriched; status still derives from stage */ }
        });
        if (alive) setEnriching(false);
      } catch (e) {
        if (alive) { setError((e as Error).message); setEnriching(false); }
      }
    })();
    return () => { alive = false; };
  }, [limit, enrich, tick]);

  return { rows, error, enriching, loading: rows === null && !error, reload: () => setTick((t) => t + 1), limit, enrich };
}

export function countBy(rows: ChequeSummary[], pred: (r: ChequeSummary) => boolean) {
  return rows.reduce((n, r) => n + (pred(r) ? 1 : 0), 0);
}
