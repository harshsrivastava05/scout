"""HTTP API for the web UI, which it also serves.

    POST /api/runs                       start a run          -> {"thread_id": ...}
    GET  /api/runs/{id}/events           its events, as server-sent events (SSE)
    POST /api/runs/{id}/resume           answer the pause it is waiting at
    POST /api/runs/{id}/retry            run the step that failed again, from its checkpoint
    GET  /api/health                     liveness, and whether an access code is needed

Each run executes in a background thread and appends to an in-memory event log.
The events endpoint replays that log from any point and then follows it live, so a
page refresh or a dropped connection picks up exactly where it left off (the browser's
EventSource resends the last event id on reconnect).
"""

import json
import logging
import os
import secrets
import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from langgraph.errors import is_invalid_resume
from langgraph.types import Command
from pydantic import BaseModel, Field, ValidationError

from scout.graph import build_graph
from scout.schemas import HiringRequest
from scout.state import RunContext

logger = logging.getLogger(__name__)

UI_DIR = Path(__file__).resolve().parent.parent / "web" / "dist"
HEARTBEAT_SECONDS = 15  # keeps proxies from closing the stream during long LLM calls

graph = build_graph()
app = FastAPI(title="Talent Market Scout")


@dataclass
class Run:
    user_id: str
    busy: bool = True  # a graph thread is working on it
    events: list[dict[str, Any]] = field(default_factory=list)
    changed: threading.Condition = field(default_factory=threading.Condition)

    def emit(self, event: str, data: dict[str, Any]) -> None:
        with self.changed:
            self.events.append({"id": len(self.events), "event": event, "data": data})
            self.changed.notify_all()

    def finish(self) -> None:
        with self.changed:
            self.busy = False
            self.changed.notify_all()


# ponytail: runs live in process memory, like the MemorySaver checkpoints they refer to;
# both are lost on restart. Move both to Postgres if runs must survive deploys.
runs: dict[str, Run] = {}


# --- Running the graph -----------------------------------------------------------------


def drive(thread_id: str, run: Run, step: Any) -> None:
    """Stream one leg of a run (start, or resume after a pause) into its event log."""
    config = {"configurable": {"thread_id": thread_id}}
    try:
        for mode, chunk in graph.stream(
            step,
            config,
            context=RunContext(user_id=run.user_id),
            stream_mode=["tasks", "updates", "custom"],
        ):
            if mode == "tasks" and "input" in chunk:  # a node started
                run.emit("step", {"node": chunk["name"], "status": "started"})
            elif mode == "updates":
                for node, change in chunk.items():
                    if node != "__interrupt__":
                        run.emit(
                            "step", {"node": node, "status": "done", **summarize(node, change)}
                        )
            elif mode == "custom":
                run.emit("progress", chunk)
    except ValidationError as exc:
        if not is_invalid_resume(exc):
            logger.exception("Run %s failed", thread_id)
            run.emit("error", {"message": "The run failed unexpectedly.", "recoverable": False})
        else:  # nothing was saved; the same pause is shown again below
            problem = exc.errors()[0]["msg"]
            run.emit(
                "error", {"message": f"That reply was not accepted: {problem}", "recoverable": True}
            )
    except Exception:
        logger.exception("Run %s failed", thread_id)
        run.emit("error", {"message": "The run failed unexpectedly.", "recoverable": False})

    try:  # the saved state, not the stream, decides how this leg ended
        state = graph.get_state(config)
        if state.interrupts:
            run.emit("pause", state.interrupts[0].value)
        elif not state.next and "brief" in state.values:
            brief = state.values["brief"]
            run.emit(
                "brief",
                {
                    "brief": brief.model_dump(mode="json"),
                    "markdown": state.values["brief_markdown"],
                },
            )
    finally:
        run.finish()


def summarize(node: str, change: dict[str, Any] | None) -> dict[str, Any]:
    """What the UI shows when a node finishes. Postings themselves never leave the server."""
    change = change or {}
    if node == "intake":
        return {
            "request": change["request"].model_dump(mode="json"),
            "questions": len(change["open_questions"]),
            "assumptions": change.get("assumptions", []),
        }
    if node == "clarify":
        return {"answers": [qa.model_dump() for qa in change.get("clarifications", [])]}
    if "plan" in change:  # plan_search, review_plan (edited) and broaden
        return {"plan": change["plan"].model_dump(mode="json"), "notes": change.get("notes", [])}
    if node == "fetch":
        calls = change["search_log"]
        return {
            "searches": len(calls),
            "new": len(change["postings"]),
            "failed": sum(bool(c.error) for c in calls),
        }
    if node == "screen":
        return {"relevant": len(change["relevant_ids"])}
    if node == "analyse_batch":
        return {"analysed": len(change.get("extractions", []))}
    if node == "compute_stats":
        stats = change["stats"]
        return {"relevant": stats.relevant, "disclosed": stats.salary.disclosed}
    return {}


def start_thread(thread_id: str, run: Run, step: Any) -> None:
    threading.Thread(target=drive, args=(thread_id, run, step), daemon=True).start()


# --- Endpoints ---------------------------------------------------------------------------


class StartRun(BaseModel):
    request: HiringRequest
    review_plan: bool = False
    user_id: str = Field("anonymous", min_length=1, max_length=64, pattern=r"^[\w-]+$")


def check_access(code: str | None) -> None:
    """Optional shared code for a public deployment, so strangers can't spend API quota."""
    required = os.getenv("ACCESS_CODE")
    if required and not secrets.compare_digest(code or "", required):
        raise HTTPException(401, "This demo needs an access code.")


def get_run(thread_id: str) -> Run:
    if (run := runs.get(thread_id)) is None:
        raise HTTPException(404, "This run no longer exists. The server may have restarted.")
    return run


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "access_code_required": bool(os.getenv("ACCESS_CODE"))}


@app.post("/api/runs", status_code=201)
def start(body: StartRun, x_access_code: str | None = Header(None)) -> dict[str, str]:
    check_access(x_access_code)
    thread_id = str(uuid.uuid4())
    runs[thread_id] = run = Run(user_id=body.user_id)
    start_thread(thread_id, run, {"request": body.request, "review_plan": body.review_plan})
    return {"thread_id": thread_id}


@app.post("/api/runs/{thread_id}/resume", status_code=202)
def resume(
    thread_id: str, reply: dict[str, Any], x_access_code: str | None = Header(None)
) -> dict[str, str]:
    check_access(x_access_code)
    run = get_run(thread_id)
    if not reply:  # LangGraph reads {} as an empty map of interrupt ids: it would answer nothing
        raise HTTPException(422, 'Send an answer, e.g. {"plan": null} to approve the plan.')
    with run.changed:
        paused = graph.get_state({"configurable": {"thread_id": thread_id}}).interrupts
        if run.busy or not paused:
            raise HTTPException(409, "This run is not waiting for an answer.")
        run.busy = True
    start_thread(thread_id, run, Command(resume=reply))
    return {"thread_id": thread_id}


@app.post("/api/runs/{thread_id}/retry", status_code=202)
def retry(thread_id: str, x_access_code: str | None = Header(None)) -> dict[str, str]:
    """Continue a run that stopped on an error. The checkpointer kept every finished step,
    so only the step that failed runs again (streaming None resumes from the checkpoint)."""
    check_access(x_access_code)
    run = get_run(thread_id)
    with run.changed:
        state = graph.get_state({"configurable": {"thread_id": thread_id}})
        if run.busy or state.interrupts or not state.next:
            raise HTTPException(409, "Only a run that stopped on an error can be retried.")
        run.busy = True
    start_thread(thread_id, run, None)
    return {"thread_id": thread_id}


@app.get("/api/runs/{thread_id}/events")
def events(thread_id: str, request: Request, after: int = -1) -> StreamingResponse:
    """Events after id `after` (-1: from the start). A browser reconnecting on its own
    sends Last-Event-ID instead, which wins."""
    run = get_run(thread_id)
    last = request.headers.get("last-event-id", "")
    first = max(0, int(last) + 1 if last.isdigit() else after + 1)
    return StreamingResponse(
        follow(run, first),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def follow(run: Run, index: int) -> Iterator[str]:
    """Replay the event log from `index`, then wait for more until the run goes idle."""
    yield "retry: 2000\n\n"
    while True:
        with run.changed:
            if index >= len(run.events) and run.busy:
                run.changed.wait(timeout=HEARTBEAT_SECONDS)
            batch, busy = run.events[index:], run.busy
        if not batch:
            if not busy:
                return
            yield ": heartbeat\n\n"
            continue
        for event in batch:
            data = json.dumps(event["data"], ensure_ascii=False)
            yield f"id: {event['id']}\nevent: {event['event']}\ndata: {data}\n\n"
        index += len(batch)


if UI_DIR.is_dir():  # the built React app; in development Vite serves it instead
    app.mount("/", StaticFiles(directory=UI_DIR, html=True), name="ui")
