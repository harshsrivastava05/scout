/*
 * Dot-matrix variant of "Loader" by Saurabh Chauhan (starc007), from beUi:
 * https://21st.dev/@starc007/components/loader (source: github.com/starc007/ui-components).
 * Only this variant is kept; colour comes from `currentColor` (red here).
 *
 * MIT License. Copyright (c) 2026 Saurabh Chauhan.
 * Permission is hereby granted, free of charge, to any person obtaining a copy of this
 * software and associated documentation files (the "Software"), to deal in the Software
 * without restriction, including without limitation the rights to use, copy, modify, merge,
 * publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons
 * to whom the Software is furnished to do so, subject to the following conditions: The above
 * copyright notice and this permission notice shall be included in all copies or substantial
 * portions of the Software. THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
 * EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS
 * FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT
 * HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF
 * CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE
 * USE OR OTHER DEALINGS IN THE SOFTWARE.
 */
import { motion, useReducedMotion } from "motion/react";

const EASE_IN_OUT = [0.77, 0, 0.175, 1] as const;

interface LoaderProps {
  size?: number; // px; everything scales from this
  speed?: number; // seconds per cycle
  label?: string; // announced to screen readers
  className?: string;
}

export function Loader({
  size = 18,
  speed = 1,
  label = "Working",
  className = "text-accent",
}: LoaderProps) {
  const reduce = useReducedMotion() ?? false;
  const n = 3;
  const gap = size * 0.14;
  const dot = (size - gap * (n - 1)) / n;
  return (
    <span
      role="status"
      aria-label={label}
      className={`inline-flex items-center justify-center ${className}`}
    >
      <span className="grid" style={{ gap, gridTemplateColumns: `repeat(${n}, ${dot}px)` }}>
        {Array.from({ length: n * n }, (_, idx) => {
          const x = idx % n;
          const y = Math.floor(idx / n);
          // Diagonal wave: cells light in order of their distance from the corner.
          const delay = ((x + y) / (2 * (n - 1))) * speed;
          return (
            <motion.span
              key={idx}
              className="rounded-full bg-current"
              style={{ width: dot, height: dot }}
              animate={
                reduce ? { opacity: [0.3, 1, 0.3] } : { opacity: [0.2, 1, 0.2], scale: [0.7, 1, 0.7] }
              }
              transition={{ duration: speed, ease: EASE_IN_OUT, repeat: Infinity, delay }}
            />
          );
        })}
      </span>
      <span className="sr-only">{label}</span>
    </span>
  );
}
