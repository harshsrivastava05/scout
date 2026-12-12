import type { MarketBrief, Pause, RunEvent, SearchProgress } from "./types";

/** One row of the timeline: a graph node that ran (parallel analysis batches share one). */
export interface Entry {
  key: string;
  node: string;
  status: "active" | "waiting" | "done";
  started: number; // tasks started (more than 1 only for parallel analysis batches)
  finished: number;
  data: Record<string, unknown>; // what the node reported when it finished
  searches: SearchProgress[]; // live searches, for the fetch node
}

export interface RunState {
  lastId: number; // id of the last event applied; events are applied exactly once
  entries: Entry[];
  pause: Pause | null;
  brief: MarketBrief | null;
  markdown: string;
  error: { message: string; recoverable: boolean } | null;
  working: boolean;
  gone: boolean;
}

export const initialRun: RunState = {
  lastId: -1,
  entries: [],
  pause: null,
  brief: null,
  markdown: "",
  error: null,
  working: true,
  gone: false,
};

export type Action =
  | RunEvent
  | { event: "resumed" }
  | { event: "retrying" }
  | { event: "gone" }
  | { event: "local-error"; message: string };

function lastIndex(entries: Entry[], node: string): number {
  return entries.findLastIndex((entry) => entry.node === node);
}

/** The event's own fields, without the envelope (id, event, node, status). */
function strip(event: object): Record<string, unknown> {
  const envelope = ["id", "event", "node", "status"];
  return Object.fromEntries(Object.entries(event).filter(([key]) => !envelope.includes(key)));
}

function update(entries: Entry[], index: number, change: Partial<Entry>): Entry[] {
  return entries.map((entry, i) => (i === index ? { ...entry, ...change } : entry));
}

export function reduce(state: RunState, action: Action): RunState {
  switch (action.event) {
    case "resumed":
      return { ...state, pause: null, error: null, working: true };
    case "retrying": {
      // The failed step starts over: drop its unfinished row (a parallel analysis row
      // keeps only the batches that finished; the failed ones are counted again).
      const entries = state.entries.flatMap((e) =>
        e.status !== "active" ? [e] : e.node === "analyse_batch" ? [{ ...e, started: e.finished }] : [],
      );
      return { ...state, entries, error: null, working: true };
    }
    case "gone":
      return { ...state, gone: true, working: false };
    case "local-error":
      return { ...state, error: { message: action.message, recoverable: true } };
  }
  if (action.id <= state.lastId) return state; // already applied (replay after reconnect)
  const next = { ...state, lastId: action.id };

  switch (action.event) {
    case "step": {
      const { node, status } = action;
      const data = strip(action);
      const i = lastIndex(state.entries, node);
      const last = state.entries[i];
      if (status === "started") {
        const parallel = node === "analyse_batch" && last?.status === "active";
        if (parallel) {
          return { ...next, working: true, entries: update(state.entries, i, { started: last.started + 1 }) };
        }
        if (last?.status === "waiting") {
          // A pause node re-runs from the top when resumed: same row, active again.
          return { ...next, working: true, entries: update(state.entries, i, { status: "active" }) };
        }
        const entry: Entry = {
          key: `${node}-${action.id}`,
          node,
          status: "active",
          started: 1,
          finished: 0,
          data: {},
          searches: [],
        };
        return { ...next, working: true, entries: [...state.entries, entry] };
      }
      if (!last) return next;
      if (node === "analyse_batch") {
        const finished = last.finished + 1;
        const analysed = Number(last.data.analysed ?? 0) + Number(data.analysed ?? 0);
        return {
          ...next,
          entries: update(state.entries, i, {
            finished,
            data: { analysed },
            status: finished >= last.started ? "done" : "active",
          }),
        };
      }
      return { ...next, entries: update(state.entries, i, { status: "done", data }) };
    }
    case "progress": {
      const i = lastIndex(state.entries, "fetch");
      if (i < 0) return next;
      const searches = [...state.entries[i].searches, strip(action) as unknown as SearchProgress];
      return { ...next, entries: update(state.entries, i, { searches }) };
    }
    case "pause": {
      const pause = strip(action) as unknown as Pause;
      const node = pause.kind === "clarify" ? "clarify" : "review_plan";
      const i = lastIndex(state.entries, node);
      const entries = i >= 0 ? update(state.entries, i, { status: "waiting" }) : state.entries;
      return { ...next, entries, pause, working: false };
    }
    case "brief":
      return { ...next, brief: action.brief, markdown: action.markdown, working: false };
    case "error":
      return {
        ...next,
        error: { message: action.message, recoverable: action.recoverable },
        working: action.recoverable ? state.working : false,
      };
  }
}
