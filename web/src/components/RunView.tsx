import { AnimatePresence, motion } from "motion/react";
import { useEffect, useReducer, useRef, useState } from "react";
import { ApiError, followRun, resumeRun, retryRun } from "../lib/api";
import { initialRun, reduce, type Action, type Entry } from "../lib/run";
import type { HiringRequest } from "../lib/types";
import { BriefView } from "./BriefView";
import { ClarifyCard, PlanReviewCard } from "./PauseCards";
import { Timeline } from "./Timeline";
import { Button, EASE_OUT, SPRING, rise } from "./ui";

interface Props {
  threadId: string;
  request: HiringRequest | null; // known when this tab started the run; else from the events
  onNewSearch: () => void;
}

export function RunView({ threadId, request, onNewSearch }: Props) {
  const [run, dispatch] = useReducer(reduce, initialRun);
  const [legs, setLegs] = useState(0); // bumped after each answer, to follow the next leg
  const [sending, setSending] = useState(false);
  const [showSteps, setShowSteps] = useState(false);
  const lastId = useRef(run.lastId);
  lastId.current = run.lastId;

  useEffect(
    () => followRun(threadId, lastId.current, dispatch, () => dispatch({ event: "gone" })),
    [threadId, legs],
  );

  /** Ask the server to continue the run, then follow the events of that next leg. */
  async function proceed(request: () => Promise<unknown>, then: Action, failure: string) {
    setSending(true);
    try {
      await request();
      dispatch(then);
      setLegs((n) => n + 1);
    } catch (err) {
      dispatch({ event: "local-error", message: err instanceof ApiError ? err.message : failure });
    } finally {
      setSending(false);
    }
  }
  const reply = (answer: Record<string, unknown>) =>
    proceed(() => resumeRun(threadId, answer), { event: "resumed" }, "Could not send your answer.");
  const retry = () => proceed(() => retryRun(threadId), { event: "retrying" }, "Could not retry the run.");

  const intake = run.entries.findLast((e) => e.node === "intake" && e.data.request);
  const shown = (intake?.data.request as HiringRequest | undefined) ?? request;
  const pauseSlot = (entry: Entry) => (
    <AnimatePresence>
      {run.pause?.kind === "clarify" && entry.node === "clarify" && (
        <ClarifyCard key={entry.key} questions={run.pause.questions} busy={sending} onReply={reply} />
      )}
      {run.pause?.kind === "review_plan" && entry.node === "review_plan" && (
        <PlanReviewCard key={entry.key} plan={run.pause.plan} busy={sending} onReply={reply} />
      )}
    </AnimatePresence>
  );

  return (
    <motion.section
      key="run"
      // the shared request-card morph keeps this view mounted while it runs: fade it out at once
      exit={{ opacity: 0, transition: { duration: 0.15 } }}
      className="mx-auto w-full max-w-4xl px-5 pt-8 pb-16"
    >
      <motion.div
        layoutId="request-card"
        transition={SPRING}
        className="mx-auto flex w-fit max-w-full items-center gap-3 rounded-full border border-line/80 bg-card py-2 pr-2 pl-5 shadow-[0_8px_24px_-16px_rgb(31_26_23/0.35)]"
      >
        <motion.span
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ delay: 0.25 }}
          className="min-w-0 truncate text-sm"
        >
          <span className="font-medium">{shown?.role ?? "Your request"}</span>
          {shown && <span className="text-muted"> · {shown.location}</span>}
        </motion.span>
        <Button variant="secondary" className="px-3.5 py-1.5 text-xs" onClick={onNewSearch}>
          New search
        </Button>
      </motion.div>

      <AnimatePresence mode="wait">
        {run.brief ? (
          <motion.div
            key="brief"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.4 }}
            className="mt-10"
          >
            <BriefView brief={run.brief} markdown={run.markdown} onNewSearch={onNewSearch} />
            <div className="-mt-12 pb-16">
              <button
                type="button"
                onClick={() => setShowSteps(!showSteps)}
                className="cursor-pointer text-sm text-muted hover:text-accent"
              >
                {showSteps ? "Hide" : "Show"} the {run.entries.length} steps the agent took
              </button>
              <AnimatePresence initial={false}>
                {showSteps && (
                  <motion.div
                    initial={{ height: 0, opacity: 0 }}
                    animate={{ height: "auto", opacity: 1 }}
                    exit={{ height: 0, opacity: 0 }}
                    transition={{ duration: 0.4, ease: EASE_OUT }}
                    className="mt-6 overflow-hidden"
                  >
                    <Timeline entries={run.entries} pauseSlot={() => null} />
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          </motion.div>
        ) : (
          <motion.div
            key="steps"
            exit={{ opacity: 0, y: -8, transition: { duration: 0.3 } }}
            className="mx-auto mt-12 max-w-2xl"
          >
            <Timeline entries={run.entries} pauseSlot={pauseSlot} />
            <AnimatePresence>
              {run.error && (
                <motion.div
                  role="alert"
                  {...rise}
                  exit={{ opacity: 0 }}
                  className="mt-2 rounded-xl bg-accent-soft px-4 py-3 text-sm text-accent"
                >
                  {run.error.message}
                  {!run.error.recoverable && (
                    <>
                      <Button className="ml-3 px-3 py-1 text-xs" onClick={retry} disabled={sending}>
                        Try again
                      </Button>
                      <Button variant="ghost" className="ml-1 px-3 py-1 text-xs" onClick={onNewSearch}>
                        Start a new search
                      </Button>
                    </>
                  )}
                </motion.div>
              )}
              {run.gone && (
                <motion.div {...rise} className="mt-2 rounded-xl bg-accent-soft px-4 py-3 text-sm text-accent">
                  This run is no longer available (the server may have restarted).
                  <Button variant="secondary" className="ml-3 px-3 py-1 text-xs" onClick={onNewSearch}>
                    Start a new search
                  </Button>
                </motion.div>
              )}
            </AnimatePresence>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.section>
  );
}
