import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";

export type ThemeMode = "light" | "dark" | "system";
export type ResolvedTheme = "light" | "dark";
interface ThemeCtx { mode: ThemeMode; resolved: ResolvedTheme; setMode: (m: ThemeMode) => void; toggle: () => void }

const Ctx = createContext<ThemeCtx>({ mode: "system", resolved: "light", setMode: () => {}, toggle: () => {} });
const KEY = "chequecheck.theme";

function readStored(): ThemeMode {
  try {
    const v = localStorage.getItem(KEY);
    return v === "light" || v === "dark" || v === "system" ? v : "system";
  } catch { return "system"; }
}

const mq = typeof window !== "undefined" ? window.matchMedia("(prefers-color-scheme: dark)") : null;

/** Applies the resolved theme to <html>, cross-fading colours briefly (skipped for reduced motion). */
function apply(resolved: ResolvedTheme, animate: boolean) {
  const root = document.documentElement;
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (animate && !reduce) {
    root.classList.add("theme-transition");
    window.setTimeout(() => root.classList.remove("theme-transition"), 360);
  }
  root.classList.toggle("dark", resolved === "dark");
  root.style.backgroundColor = resolved === "dark" ? "#080B12" : "#F7FAF8";
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [mode, setModeState] = useState<ThemeMode>(readStored);
  const [prefersDark, setPrefersDark] = useState(mq?.matches ?? false);
  const resolved: ResolvedTheme = mode === "system" ? (prefersDark ? "dark" : "light") : mode;

  useEffect(() => {
    if (!mq) return;
    const on = (e: MediaQueryListEvent) => setPrefersDark(e.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);

  const first = useRef(true);
  useEffect(() => { apply(resolved, !first.current); first.current = false; }, [resolved]);

  const setMode = useCallback((m: ThemeMode) => {
    setModeState(m);
    try { localStorage.setItem(KEY, m); } catch { /* storage unavailable: theme still applies for this session */ }
  }, []);
  const toggle = useCallback(() => setMode(resolved === "dark" ? "light" : "dark"), [resolved, setMode]);

  return <Ctx.Provider value={{ mode, resolved, setMode, toggle }}>{children}</Ctx.Provider>;
}

export const useTheme = () => useContext(Ctx);
