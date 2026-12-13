import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { useEffect, useState } from "react";
import { RequestForm } from "./components/RequestForm";
import { RunView } from "./components/RunView";
import { startRun } from "./lib/api";
import { DEMO } from "./lib/demo";
import type { HiringRequest } from "./lib/types";

/** Switching page: the old one fades out, then the new one fades in, never both at once. */
const SWAP = {
  initial: { opacity: 0 },
  animate: { opacity: 1, transition: { delay: 0.12, duration: 0.25 } },
  exit: { opacity: 0, transition: { duration: 0.15 } },
};

type View = { name: "form" } | { name: "run"; threadId: string; request: HiringRequest | null };

/** The run id lives in the URL (#/run/<id>), so a refresh brings the same run back. */
function fromUrl(): View {
  const match = location.hash.match(/^#\/run\/([\w-]+)$/);
  return match ? { name: "run", threadId: match[1], request: null } : { name: "form" };
}

export default function App() {
  const [view, setView] = useState<View>(fromUrl);

  useEffect(() => {
    const onHash = () =>
      setView((current) => {
        const next = fromUrl();
        const same = next.name === "run" && current.name === "run" && next.threadId === current.threadId;
        return same || (next.name === "form" && current.name === "form") ? current : next;
      });
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);

  async function start(request: HiringRequest, reviewPlan: boolean) {
    const { thread_id } = await startRun(request, reviewPlan);
    setView({ name: "run", threadId: thread_id, request });
    history.pushState(null, "", `#/run/${thread_id}`);
  }

  function newSearch() {
    setView({ name: "form" });
    history.pushState(null, "", location.pathname + location.search); // keeps ?demo
    scrollTo({ top: 0, behavior: "smooth" });
  }

  return (
    <MotionConfig reducedMotion="user">
      <header className="mx-auto flex w-full max-w-6xl items-center justify-between px-5 pt-6">
        <button type="button" onClick={newSearch} className="cursor-pointer font-hand text-4xl leading-none text-accent">
          Scout
        </button>
        {DEMO ? (
          <span className="rounded-full bg-accent-soft px-3 py-1 text-xs text-accent">
            Demo: replays a recorded run (Engineer, Texas), no live calls
          </span>
        ) : (
          <span className="hidden text-xs text-muted sm:block">Talent market briefs from live job postings</span>
        )}
      </header>
      <main>
        <AnimatePresence mode="popLayout" initial={false}>
          {view.name === "form" ? (
            <motion.div key="form" {...SWAP}>
              <RequestForm onStart={start} />
            </motion.div>
          ) : (
            <motion.div key={view.threadId} {...SWAP}>
              <RunView threadId={view.threadId} request={view.request} onNewSearch={newSearch} />
            </motion.div>
          )}
        </AnimatePresence>
      </main>
    </MotionConfig>
  );
}
