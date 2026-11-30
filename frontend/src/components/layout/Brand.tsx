import { useTheme } from "../../context/ThemeContext";
import { Moon, Sun } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { Tooltip } from "../common/primitives";

/** Fixed, slow ambient layer: drifting radial light, dot grid, faint sweep. Disabled under reduced motion (CSS). */
export function AmbientBackground() {
  return (
    <div className="ambient" aria-hidden>
      <div className="orb orb-1" />
      <div className="orb orb-2" />
      <div className="orb orb-3" />
      <div className="grid-layer" />
      <div className="sweep" />
    </div>
  );
}

export function LogoMark({ size = 32 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden className="shrink-0">
      <defs>
        <linearGradient id="cc-logo" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="var(--cc-accent)" />
          <stop offset="1" stopColor="var(--cc-accent-2)" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="9" fill="url(#cc-logo)" />
      <rect x="6" y="9" width="20" height="14" rx="2.5" fill="none" stroke="white" strokeOpacity="0.55" strokeWidth="1.4" />
      <path d="M10.5 16.2l3.3 3.3 7.4-7.4" stroke="white" strokeWidth="2.4" fill="none" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function ThemeToggle() {
  const { resolved, toggle } = useTheme();
  const next = resolved === "dark" ? "light" : "dark";
  return (
    <Tooltip content={`Switch to ${next} theme`}>
      <button type="button" onClick={toggle} aria-label={`Switch to ${next} theme`}
        className="btn btn-ghost btn-icon relative overflow-hidden">
        <AnimatePresence mode="wait" initial={false}>
          <motion.span key={resolved} initial={{ rotate: -70, opacity: 0, scale: 0.6 }} animate={{ rotate: 0, opacity: 1, scale: 1 }}
            exit={{ rotate: 70, opacity: 0, scale: 0.6 }} transition={{ duration: 0.22 }} className="flex">
            {resolved === "dark" ? <Moon className="h-[18px] w-[18px]" /> : <Sun className="h-[18px] w-[18px]" />}
          </motion.span>
        </AnimatePresence>
      </button>
    </Tooltip>
  );
}
