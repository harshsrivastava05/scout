import type { RunEvent } from "./types";

/**
 * Demo mode (?demo in the URL): the page replays a real recorded run ("Engineer" in Texas,
 * public/demo-run.json) instead of calling the server, so it can be shown or recorded
 * without spending API quota. Run id "demo-brief" skips straight to the finished brief.
 */
export const DEMO = new URLSearchParams(location.search).has("demo");

const DONE_MS: Record<string, number> = {
  intake: 1800,
  plan_search: 2200,
  fetch: 600,
  screen: 3500,
  analyse_batch: 1300,
  compute_stats: 700,
  write_brief: 4500,
};

/** How long an event waits before it shows: the real run, about four times faster. */
function wait(e: RunEvent): number {
  if (e.event === "step") {
    if (e.status === "started") return e.node === "analyse_batch" ? 80 : 400;
    return DONE_MS[e.node] ?? 300;
  }
  return e.event === "progress" ? 700 : 500;
}

let log: Promise<RunEvent[]> | undefined;

/** Plays the recorded events after `afterId`, stopping at the next pause, like the server does. */
export function replay(threadId: string, afterId: number, onEvent: (event: RunEvent) => void): () => void {
  const instant = threadId === "demo-brief";
  let timer: ReturnType<typeof setTimeout> | undefined;
  let stopped = false;
  log ??= fetch("/demo-run.json").then((r) => r.json());
  log.then((events) => {
    const rest = events.filter((e) => e.id > afterId);
    if (instant) return rest.forEach((e) => !stopped && onEvent(e));
    const play = (i: number) => {
      if (stopped || i >= rest.length) return;
      timer = setTimeout(() => {
        onEvent(rest[i]);
        if (rest[i].event !== "pause") play(i + 1);
      }, wait(rest[i]));
    };
    play(0);
  });
  return () => {
    stopped = true;
    clearTimeout(timer);
  };
}
