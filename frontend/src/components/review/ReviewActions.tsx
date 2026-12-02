import { useState } from "react";
import { MessageSquare, Play } from "lucide-react";
import { api, type Lifecycle, type Session } from "../../api";
import { dateTime } from "../../format";
import { useToast } from "../../context/ToastContext";
import { InlineAlert, TextArea } from "../common/primitives";
import { Button } from "../common/Button";
import { Person } from "../display/Person";

/** Phase 8: "Start review" (records who is working on the cheque) and review remarks. Both are recorded under the
 *  signed-in person by the server; nothing here names an actor. */
export function ReviewActions({ chequeId, s, lifecycle, canStart, canRemark, onDone }: {
  chequeId: string; s: Session; lifecycle: Lifecycle | null; canStart: boolean; canRemark: boolean; onDone: () => void;
}) {
  const { toast } = useToast();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState<"start" | "remark" | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const started = [...(lifecycle?.stages ?? [])].reverse().find((x) => x.stage === "Review started");
  const returned = [...(lifecycle?.stages ?? [])].reverse().find((x) => x.stage === "Returned by checker");
  const current = started && (!returned || started.at > returned.at) ? started : null;
  const mine = current?.actor.user_id && current.actor.user_id === s.user_id;
  const remarks = (lifecycle?.stages ?? []).filter((x) => x.stage === "Remark added");

  async function start() {
    setBusy("start"); setErr(null);
    try { await api.startReview(chequeId); toast("success", "Review started", "Recorded under your name"); onDone(); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(null); }
  }
  async function remark() {
    setBusy("remark"); setErr(null);
    try { await api.addRemark(chequeId, text.trim()); setText(""); toast("success", "Remark added"); onDone(); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(null); }
  }
  return (
    <div className="space-y-3 rounded-[10px] border border-line bg-surface p-3.5">
      {canStart && (
        <div className="flex flex-wrap items-center gap-3">
          {current ? <span className="text-sm text-fg-muted">Review started {dateTime(current.at)} by</span> : <span className="text-sm text-fg-muted">No one has started reviewing this cheque.</span>}
          {current && <Person a={current.actor} compact />}
          {!mine && <Button size="sm" icon={Play} onClick={start} loading={busy === "start"}>{current ? "Take over review" : "Start review"}</Button>}
        </div>
      )}
      {remarks.length > 0 && (
        <ul className="space-y-2">
          {remarks.map((r) => (
            <li key={r.audit_row} className="rounded-[8px] bg-sunken/60 p-2.5 text-sm">
              <div className="mb-1 flex flex-wrap items-center gap-2 text-xs text-fg-subtle"><Person a={r.actor} compact /> · {dateTime(r.at)}</div>
              <p className="whitespace-pre-wrap text-fg">{String(r.text ?? "")}</p>
            </li>
          ))}
        </ul>
      )}
      {canRemark && (
        <div className="space-y-2">
          <TextArea label="Review remark" rows={2} value={text} onChange={(e) => setText(e.target.value)} hint="Visible to everyone who can view this cheque; recorded under your name and cannot be edited." />
          <Button size="sm" variant="secondary" icon={MessageSquare} onClick={remark} loading={busy === "remark"} disabled={text.trim().length < 3}>Add remark</Button>
        </div>
      )}
      {err && <InlineAlert tone="danger">{err}</InlineAlert>}
    </div>
  );
}
