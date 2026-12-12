import { animate, motion, useReducedMotion, type HTMLMotionProps } from "motion/react";
import { useEffect, useRef, type ReactNode } from "react";
import type { Confidence, OutlookRating } from "../lib/types";

export const EASE_OUT = [0.16, 1, 0.3, 1] as const;
export const SPRING = { type: "spring", stiffness: 300, damping: 30 } as const;
const PRESS = { type: "spring", stiffness: 500, damping: 30, mass: 0.6 } as const;

/** Entrance used everywhere: fade and a small rise (opacity and transform only, so it stays on the compositor). */
export const rise = {
  initial: { opacity: 0, y: 10 },
  animate: { opacity: 1, y: 0 },
  transition: { duration: 0.45, ease: EASE_OUT },
};

type ButtonProps = HTMLMotionProps<"button"> & { variant?: "primary" | "secondary" | "ghost" };

const BUTTON = {
  primary:
    "bg-accent text-card shadow-[0_1px_0_rgb(0_0_0/0.06),0_10px_24px_-10px_rgb(179_38_30/0.6)] hover:bg-[#a0211a]",
  secondary: "bg-card text-ink border border-line hover:border-accent/70",
  ghost: "text-muted hover:text-accent",
};

export function Button({ variant = "primary", className = "", ...props }: ButtonProps) {
  return (
    <motion.button
      whileHover={{ y: -1 }}
      whileTap={{ scale: 0.98 }}
      transition={PRESS}
      className={`inline-flex shrink-0 cursor-pointer items-center justify-center gap-2 whitespace-nowrap rounded-full px-5 py-2.5 text-sm font-medium transition-colors disabled:pointer-events-none disabled:opacity-50 ${BUTTON[variant]} ${className}`}
      {...props}
    />
  );
}

export function Card({ className = "", children }: { className?: string; children: ReactNode }) {
  return (
    <div
      className={`relative rounded-2xl border border-line/80 bg-card shadow-[0_1px_2px_rgb(31_26_23/0.04),0_16px_40px_-24px_rgb(31_26_23/0.25)] ${className}`}
    >
      {children}
    </div>
  );
}

/** The signature touch: a yellow outline that draws itself around a card. */
export function TraceBorder({ radius = 16 }: { radius?: number }) {
  return (
    <svg aria-hidden className="pointer-events-none absolute inset-0 h-full w-full overflow-visible">
      <motion.rect
        x={1}
        y={1}
        rx={radius}
        style={{ width: "calc(100% - 2px)", height: "calc(100% - 2px)" }}
        fill="none"
        stroke="var(--color-line)"
        strokeWidth={2}
        initial={{ pathLength: 0, opacity: 0 }}
        animate={{ pathLength: 1, opacity: 1 }}
        transition={{ duration: 1.1, ease: EASE_OUT }}
      />
    </svg>
  );
}

/** A short handwritten aside (Caveat). Never for data or anything longer than a line. */
export function Aside({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <p className={`font-hand text-2xl leading-none text-accent ${className}`}>{children}</p>;
}

export function Chip({
  selected = false,
  className = "",
  ...props
}: HTMLMotionProps<"button"> & { selected?: boolean }) {
  return (
    <motion.button
      type="button"
      whileTap={{ scale: 0.97 }}
      transition={PRESS}
      aria-pressed={selected}
      className={`cursor-pointer rounded-full border px-3.5 py-1.5 text-sm transition-colors ${
        selected
          ? "border-accent bg-accent-soft text-accent"
          : "border-line bg-card text-ink hover:border-accent/60"
      } ${className}`}
      {...props}
    />
  );
}

export function Check({ className = "" }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden className={`h-3.5 w-3.5 ${className}`}>
      <motion.path
        d="M3.5 8.5l3 3 6-7"
        fill="none"
        stroke="currentColor"
        strokeWidth={2.2}
        strokeLinecap="round"
        strokeLinejoin="round"
        initial={{ pathLength: 0 }}
        animate={{ pathLength: 1 }}
        transition={{ duration: 0.45, ease: EASE_OUT }}
      />
    </svg>
  );
}

/** Counts up from 0 once; shows the final value at once if motion is reduced. */
export function Ticker({ value, format }: { value: number; format: (n: number) => string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const formatRef = useRef(format);
  const reduce = useReducedMotion();
  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    if (reduce) {
      node.textContent = formatRef.current(value);
      return;
    }
    const controls = animate(0, value, {
      duration: 1.2,
      ease: EASE_OUT,
      onUpdate: (v) => (node.textContent = formatRef.current(v)),
    });
    return () => controls.stop();
  }, [value, reduce]);
  return <span ref={ref} className="tabular">{format(reduce ? value : 0)}</span>;
}

const OUTLOOK: Record<OutlookRating, string> = {
  Favourable: "bg-line text-ink",
  Competitive: "border border-accent text-accent bg-card",
  "Hard to fill": "bg-accent text-card",
};

export function OutlookBadge({ rating }: { rating: OutlookRating }) {
  return (
    <span className={`inline-flex rounded-full px-3 py-1 text-sm font-medium ${OUTLOOK[rating]}`}>
      {rating}
    </span>
  );
}

const CONFIDENCE: Record<Confidence, string> = {
  High: "bg-accent text-card",
  Medium: "border border-accent text-accent",
  Low: "border border-dashed border-line text-mustard",
};

export function ConfidenceBadge({ level }: { level: Confidence }) {
  return (
    <span
      title={`${level} confidence`}
      className={`inline-flex shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium ${CONFIDENCE[level]}`}
    >
      {level}
    </span>
  );
}

export const FIELD =
  "w-full rounded-xl border border-field bg-paper/50 px-4 py-3 text-[15px] text-ink outline-none transition placeholder:text-muted/70 focus:border-accent focus:bg-card focus:ring-4 focus:ring-accent/10";

export function Label({ children, htmlFor }: { children: ReactNode; htmlFor: string }) {
  return (
    <label htmlFor={htmlFor} className="mb-1.5 block text-xs font-medium tracking-wide text-muted uppercase">
      {children}
    </label>
  );
}
