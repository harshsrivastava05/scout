import { AnimatePresence, motion } from "motion/react";
import type { ReactNode } from "react";
import { MARKETS } from "../lib/format";
import type { Entry } from "../lib/run";
import type { QA, SearchPlan } from "../lib/types";
import { Loader } from "./Loader";
import { Check, EASE_OUT, SPRING } from "./ui";

// [while running, when done] for each graph node.
const TITLES: Record<string, [string, string]> = {
  intake: ["Reading your request", "Read the request"],
  clarify: ["Waiting for your answers", "Got your answers"],
  plan_search: ["Planning the search", "Planned the search"],
  review_plan: ["Waiting for you to approve the plan", "Plan approved"],
  fetch: ["Searching live job postings", "Searched live job postings"],
  screen: ["Checking which postings fit the role", "Kept the postings that fit"],
  broaden: ["Too few postings: broadening the search", "Broadened the search"],
  analyse_batch: ["Reading postings for skills, seniority and work mode", "Read every posting"],
  compute_stats: ["Computing pay, demand and skill figures", "Computed the market figures"],
  write_brief: ["Writing the brief and checking every figure", "Wrote the brief"],
};

function title(entry: Entry): string {
  const [running, done] = TITLES[entry.node] ?? [entry.node, entry.node];
  if (entry.status !== "done") return running;
  if (entry.node === "intake" && Number(entry.data.questions) > 0) return "Found something to clarify";
  if (entry.node === "review_plan" && entry.data.plan) return "You edited the plan";
  return done;
}

function PlanLine({ plan }: { plan: SearchPlan }) {
  return (
    <div className="mt-2 flex flex-wrap gap-1.5">
      {plan.title_variants.map((t) => (
        <span key={t} className="rounded-full border border-line bg-card px-2.5 py-0.5 text-xs">
          {t}
        </span>
      ))}
      <span className="rounded-full bg-line-soft px-2.5 py-0.5 text-xs text-ink">
        {plan.where || "whole country"}, {MARKETS[plan.country] ?? plan.country}
      </span>
      <span className="rounded-full bg-line-soft px-2.5 py-0.5 text-xs text-ink">
        last {plan.max_days_old} days · aim for {plan.target_postings}
      </span>
    </div>
  );
}

function Detail({ entry }: { entry: Entry }) {
  const d = entry.data;
  const muted = "text-sm text-muted";
  switch (entry.node) {
    case "intake": {
      const request = d.request as { role: string; location: string } | undefined;
      return request ? <p className={muted}>{request.role} · {request.location}</p> : null;
    }
    case "clarify": {
      const answers = (d.answers as QA[] | undefined) ?? [];
      return (
        <ul className="mt-1 space-y-0.5">
          {answers.map((qa) => (
            <li key={qa.question} className={muted}>
              {qa.question} <span className="text-ink">→ {qa.answer}</span>
            </li>
          ))}
        </ul>
      );
    }
    case "plan_search":
    case "review_plan":
    case "broaden":
      return d.plan ? <PlanLine plan={d.plan as SearchPlan} /> : null;
    case "fetch":
      return <Searches entry={entry} />;
    case "screen":
      return entry.status === "done" ? (
        <p className={muted}>{String(d.relevant)} relevant postings</p>
      ) : null;
    case "analyse_batch":
      return (
        <p className={muted}>
          {entry.finished} of {entry.started} batches done in parallel
          {d.analysed ? ` · ${String(d.analysed)} postings read` : ""}
        </p>
      );
    case "compute_stats":
      return entry.status === "done" ? (
        <p className={muted}>
          {String(d.relevant)} relevant · {String(d.disclosed)} disclose pay
        </p>
      ) : null;
    default:
      return null;
  }
}

function Searches({ entry }: { entry: Entry }) {
  const last = entry.searches.at(-1);
  const done = entry.status === "done";
  return (
    <div className="mt-2">
      <ul className="space-y-1">
        <AnimatePresence initial={false}>
          {entry.searches.map((s, i) => (
            <motion.li
              key={i}
              initial={{ opacity: 0, x: -6 }}
              animate={{ opacity: 1, x: 0 }}
              transition={{ duration: 0.3, ease: EASE_OUT }}
              className="flex items-baseline justify-between gap-3 text-sm"
            >
              <span className="truncate text-ink">{s.query}</span>
              <span className={`tabular shrink-0 ${s.error ? "text-accent" : "text-muted"}`}>
                {s.error ? "failed" : `${s.returned} found · ${s.new} new`}
              </span>
            </motion.li>
          ))}
        </AnimatePresence>
      </ul>
      {last && (
        <div className="mt-2.5 flex items-center gap-3">
          <div className="h-1 flex-1 overflow-hidden rounded-full bg-line-soft">
            <motion.div
              className="h-full origin-left rounded-full bg-accent"
              animate={{ scaleX: Math.min(1, last.unique / last.target) }}
              transition={SPRING}
            />
          </div>
          <span className="tabular text-xs text-muted">
            {last.unique} / {last.target} unique{done ? "" : " so far"}
          </span>
        </div>
      )}
    </div>
  );
}

function Marker({ status }: { status: Entry["status"] }) {
  return (
    <span className="absolute top-0 left-0 grid h-6 w-6 place-items-center rounded-full bg-paper">
      {status === "active" && <Loader size={14} />}
      {status === "waiting" && (
        <motion.span
          className="h-3 w-3 rounded-full border-2 border-accent"
          animate={{ scale: [1, 1.25, 1] }}
          transition={{ duration: 1.6, repeat: Infinity, ease: "easeInOut" }}
        />
      )}
      {status === "done" && (
        <span className="grid h-5 w-5 place-items-center rounded-full bg-accent-soft text-accent">
          <Check />
        </span>
      )}
    </span>
  );
}

interface Props {
  entries: Entry[];
  pauseSlot: (entry: Entry) => ReactNode; // the pause card, under the step that is waiting
}

export function Timeline({ entries, pauseSlot }: Props) {
  return (
    <ol aria-live="polite" className="relative">
      <AnimatePresence initial={false}>
        {entries.map((entry, i) => (
          <motion.li
            key={entry.key}
            layout="position"
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.45, ease: EASE_OUT }}
            className="relative pb-6 pl-10"
          >
            {i < entries.length - 1 && (
              <motion.span
                aria-hidden
                className="absolute top-7 bottom-1 left-[11.5px] w-px origin-top bg-line"
                initial={{ scaleY: 0 }}
                animate={{ scaleY: 1 }}
                transition={{ duration: 0.5, ease: EASE_OUT }}
              />
            )}
            <Marker status={entry.status} />
            <p
              className={`text-[15px] font-medium ${
                entry.status === "active" ? "shimmer" : entry.status === "waiting" ? "text-accent" : "text-ink"
              }`}
            >
              {title(entry)}
            </p>
            <Detail entry={entry} />
            {entry.status === "waiting" && pauseSlot(entry)}
          </motion.li>
        ))}
      </AnimatePresence>
    </ol>
  );
}
