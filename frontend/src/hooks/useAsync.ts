import { useCallback, useEffect, useRef, useState } from "react";

export interface AsyncState<T> { data: T | null; error: string | null; loading: boolean; reload: () => void; setData: (d: T) => void }

/**
 * Runs `fn` on mount and whenever `deps` change. `reload()` refetches *without* clearing existing data,
 * so tables never flash empty and users never lose their place (no destructive auto-refresh).
 */
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[]): AsyncState<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  const fnRef = useRef(fn);
  fnRef.current = fn;

  useEffect(() => {
    let alive = true;
    setLoading(true);
    fnRef.current()
      .then((d) => { if (alive) { setData(d); setError(null); } })
      .catch((e: Error) => { if (alive) setError(e.message); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [...deps, tick]); // eslint-disable-line react-hooks/exhaustive-deps

  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { data, error, loading, reload, setData };
}

export function useDebounced<T>(value: T, ms = 220): T {
  const [v, setV] = useState(value);
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return v;
}

/** Fetches an authenticated blob (e.g. the cheque image) and exposes it as an object URL, revoked on unmount. */
export function useBlobUrl(load: (() => Promise<Blob>) | null, key: string): { url: string | null; error: boolean } {
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState(false);
  const loadRef = useRef(load);
  loadRef.current = load;
  useEffect(() => {
    if (!loadRef.current) return;
    let u: string | null = null, alive = true;
    setUrl(null); setError(false);
    loadRef.current().then((b) => { if (alive) { u = URL.createObjectURL(b); setUrl(u); } }).catch(() => alive && setError(true));
    return () => { alive = false; if (u) URL.revokeObjectURL(u); };
  }, [key]);
  return { url, error };
}
