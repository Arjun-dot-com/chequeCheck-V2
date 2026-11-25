import { useEffect, useState } from "react";
import { api } from "../api";
import { Badge, Button, Card, ErrorBox } from "../components/ui";

export default function AuditPage({ id }: { id?: string }) {
  const [cid, setCid] = useState(id ?? "");
  const [data, setData] = useState<Awaited<ReturnType<typeof api.audit>> | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = (x: string) => { setErr(null); api.audit(x.trim()).then(setData).catch((e) => { setData(null); setErr(e.message); }); };
  useEffect(() => { if (id) load(id); }, [id]);
  return (
    <div className="space-y-4">
      <Card title="Audit timeline">
        <div className="flex gap-2">
          <input className="flex-1 rounded border px-2 py-1 font-mono text-sm" placeholder="cheque id" value={cid} onChange={(e) => setCid(e.target.value)} />
          <Button onClick={() => load(cid)}>Show</Button>
        </div>
        <div className="mt-2"><ErrorBox error={err} /></div>
      </Card>
      {data && (
        <Card title="Events" right={data.chain.ok
          ? <Badge cls="bg-emerald-100 text-emerald-800">hash chain verified — {data.chain.detail}</Badge>
          : <Badge cls="bg-rose-100 text-rose-800">hash chain BROKEN at row {data.chain.first_bad_row}</Badge>}>
          <ol className="space-y-2 text-sm">
            {data.events.map((e) => (
              <li key={e.id} className="border-l-2 border-slate-300 pl-3">
                <div><span className="text-slate-500">{e.at.replace("T", " ").slice(0, 23)}</span> · <b>{e.actor}</b> · {e.action}</div>
                <div className="font-mono text-xs text-slate-600 break-all">{JSON.stringify(e.payload)}</div>
                <div className="font-mono text-[10px] text-slate-400">hash {e.hash.slice(0, 16)}…</div>
              </li>
            ))}
          </ol>
        </Card>
      )}
    </div>
  );
}
