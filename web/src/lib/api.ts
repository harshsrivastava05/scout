import { DEMO, replay } from "./demo";
import type { HiringRequest, RunEvent } from "./types";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** A random id kept in this browser, so the server can remember your currency. */
export function userId(): string {
  let id = localStorage.getItem("scout-user");
  if (!id) {
    id = crypto.randomUUID();
    localStorage.setItem("scout-user", id);
  }
  return id;
}

export function accessCode(): string {
  return sessionStorage.getItem("scout-access-code") ?? "";
}

export function setAccessCode(code: string): void {
  sessionStorage.setItem("scout-access-code", code);
}

async function post<T>(url: string, body: unknown): Promise<T> {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Access-Code": accessCode() },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    const message = Array.isArray(detail) ? detail[0]?.msg : detail;
    throw new ApiError(response.status, message ?? `Request failed (${response.status}).`);
  }
  return response.json();
}

export async function health(): Promise<{ access_code_required: boolean }> {
  if (DEMO) return { access_code_required: false };
  const response = await fetch("/api/health");
  return response.json();
}

export function startRun(request: HiringRequest, reviewPlan: boolean) {
  if (DEMO) return Promise.resolve({ thread_id: "demo" });
  return post<{ thread_id: string }>("/api/runs", {
    request,
    review_plan: reviewPlan,
    user_id: userId(),
  });
}

export function resumeRun(threadId: string, reply: Record<string, unknown>) {
  if (DEMO) return Promise.resolve({ thread_id: threadId });
  return post<{ thread_id: string }>(`/api/runs/${threadId}/resume`, reply);
}

/** Re-run the step that failed; the server keeps every step that finished. */
export function retryRun(threadId: string) {
  if (DEMO) return Promise.resolve({ thread_id: threadId });
  return post<{ thread_id: string }>(`/api/runs/${threadId}/retry`, {});
}

const EVENTS = ["step", "progress", "pause", "brief", "error"] as const;

/**
 * Follow a run's events from just after `afterId`. The stream ends at a pause, the brief
 * or a fatal error; the browser reconnects on its own after network drops.
 * Returns a function that stops following.
 */
export function followRun(
  threadId: string,
  afterId: number,
  onEvent: (event: RunEvent) => void,
  onGone: () => void,
): () => void {
  if (DEMO) return replay(threadId, afterId, onEvent);
  const source = new EventSource(`/api/runs/${threadId}/events?after=${afterId}`);
  for (const name of EVENTS) {
    source.addEventListener(name, (message: MessageEvent<string>) => {
      if (!message.data) return; // the browser's own connection "error" event carries no data
      const event = { id: Number(message.lastEventId), event: name, ...JSON.parse(message.data) };
      onEvent(event as RunEvent);
      const fatal = name === "error" && !event.recoverable;
      if (name === "pause" || name === "brief" || fatal) source.close();
    });
  }
  source.onerror = (event) => {
    // Our server's own "error" events land here too (same event name); they carry data
    // and were handled above. A real connection error: CLOSED means the server refused
    // the stream (e.g. 404 after a restart); otherwise the browser is already retrying.
    if (event instanceof MessageEvent) return;
    if (source.readyState === EventSource.CLOSED) onGone();
  };
  return () => source.close();
}
