// Tiny hash router (the app is served as static files by FastAPI at "/", so hash routing needs no server rewrites).
// Supports "#/path/segments?key=value" and an unsaved-changes guard.
import { useEffect, useState } from "react";

export interface Route { path: string; parts: string[]; query: URLSearchParams; raw: string }

function parse(hash: string): Route {
  const raw = hash.replace(/^#/, "") || "/";
  const [p, q = ""] = raw.split("?");
  const parts = p.replace(/^\/+|\/+$/g, "").split("/").filter(Boolean).map(decodeURIComponent);
  return { path: "/" + parts.join("/"), parts, query: new URLSearchParams(q), raw };
}

/* ── Unsaved-changes guard ───────────────────────────────────────── */
let guardMessage: string | null = null;
/** Register a message to confirm before leaving the current page; pass null to clear. */
export function setNavigationGuard(message: string | null) { guardMessage = message; }

let lastHash = typeof location !== "undefined" ? location.hash : "";
let restoring = false;
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((l) => l());

if (typeof window !== "undefined") {
  addEventListener("hashchange", () => {
    if (restoring) { restoring = false; return; }
    if (guardMessage && !window.confirm(guardMessage)) {
      restoring = true;
      location.hash = lastHash; // put the user back where they were; their input is untouched
      return;
    }
    guardMessage = null;
    lastHash = location.hash;
    notify();
  });
  addEventListener("beforeunload", (e) => { if (guardMessage) { e.preventDefault(); } });
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parse(location.hash));
  useEffect(() => {
    const on = () => setRoute(parse(location.hash));
    listeners.add(on);
    return () => { listeners.delete(on); };
  }, []);
  return route;
}

export function navigate(to: string) {
  const target = to.startsWith("#") ? to : `#${to}`;
  if (location.hash === target) return;
  location.hash = target;
}

/** Updates the query string of the current route without adding history noise. */
export function setQuery(updates: Record<string, string | null>) {
  const r = parse(location.hash);
  for (const [k, v] of Object.entries(updates)) {
    if (v === null || v === "") r.query.delete(k); else r.query.set(k, v);
  }
  const qs = r.query.toString();
  const next = `#${r.path}${qs ? `?${qs}` : ""}`;
  history.replaceState(null, "", next);
  lastHash = next;
  notify(); // filters are not navigation: never triggers the unsaved-changes guard
}

export const href = (path: string) => `#${path}`;
