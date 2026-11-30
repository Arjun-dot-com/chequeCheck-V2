// Live pipeline progress over Server-Sent Events: GET /cheques/{id}/events?token=…
// EventSource cannot send an Authorization header, so the backend issues short-lived, events-scoped tokens
// (returned by POST /cheques, or by POST /auth/events-token). The stream replays the full stage history
// first, then live updates, and ends with a `done` event at a terminal stage. Nothing here is simulated.
import { useEffect, useRef, useState } from "react";
import { api, session } from "../api";

export interface StageEvent { stage: string; at: string; run?: number }
export type StreamStatus = "idle" | "connecting" | "live" | "reconnecting" | "done" | "error";

const MAX_RETRIES = 4;

export function useChequeEvents(id: string | null, opts: { initialToken?: string | null; enabled?: boolean } = {}) {
  const { initialToken = null, enabled = true } = opts;
  const [events, setEvents] = useState<StageEvent[]>([]);
  const [status, setStatus] = useState<StreamStatus>("idle");
  const [finalStage, setFinalStage] = useState<string | null>(null);
  const tokenRef = useRef<string | null>(initialToken);
  tokenRef.current = tokenRef.current ?? initialToken;

  useEffect(() => {
    if (!id || !enabled) return;
    let es: EventSource | null = null;
    let retries = 0;
    let closed = false;
    let timer: number | undefined;
    setEvents([]); setFinalStage(null); setStatus("connecting");

    const open = async () => {
      if (closed) return;
      let token = tokenRef.current;
      if (!token) {
        try { token = (await api.eventsToken()).token; tokenRef.current = token; }
        catch { if (!session.get()) { setStatus("error"); return; } return retry(); }
      }
      if (closed) return;
      es = new EventSource(`/cheques/${encodeURIComponent(id)}/events?token=${encodeURIComponent(token)}`);
      es.onopen = () => { retries = 0; setStatus("live"); };
      es.addEventListener("stage", (e) => {
        try {
          const ev = JSON.parse((e as MessageEvent).data) as StageEvent;
          // The server replays history from the start on every (re)connect: de-duplicate by stage+time.
          setEvents((list) => list.some((x) => x.stage === ev.stage && x.at === ev.at) ? list : [...list, ev]);
        } catch { /* ignore malformed frame */ }
      });
      es.addEventListener("done", (e) => {
        try { setFinalStage((JSON.parse((e as MessageEvent).data) as { stage: string }).stage); } catch { /* noop */ }
        setStatus("done");
        closed = true;
        es?.close();
      });
      es.onerror = () => {
        es?.close();
        if (closed) return;
        tokenRef.current = null; // the short-lived token may have expired: fetch a fresh one
        retry();
      };
    };
    const retry = () => {
      if (closed) return;
      if (retries >= MAX_RETRIES) { setStatus("error"); return; }
      retries += 1;
      setStatus("reconnecting");
      timer = window.setTimeout(open, 800 * 2 ** (retries - 1));
    };

    void open();
    return () => { closed = true; window.clearTimeout(timer); es?.close(); };
  }, [id, enabled]);

  return { events, status, finalStage };
}
