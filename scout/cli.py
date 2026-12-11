"""Run the agent in a terminal.

    uv run python -m scout.cli "Data Analyst" "Bangalore"
    uv run python -m scout.cli "Engineer" "Texas" --review-plan --save samples/engineer-texas

When the agent pauses, answer at the prompt; the run resumes on the same thread.
--save writes brief.json, brief.md and transcript.md (everything shown and typed).
"""

import argparse
import json
import logging
import sys
import uuid
from pathlib import Path
from typing import Any

from langgraph.errors import is_invalid_resume
from langgraph.types import Command
from pydantic import ValidationError

from scout.graph import build_graph
from scout.schemas import HiringRequest
from scout.state import RunContext

transcript: list[str] = []


def say(text: str = "") -> None:
    print(text)
    transcript.append(text)


def ask(question: str) -> str:
    try:
        answer = input(question)
    except EOFError:  # piped input ran out: treat as no answer
        answer = ""
    transcript.append(f"{question}{answer}")
    return answer


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Talent Market Scout")
    parser.add_argument("role", help='e.g. "Data Analyst"')
    parser.add_argument("location", help='e.g. "Bangalore"')
    parser.add_argument(
        "--seniority", choices=["intern", "junior", "mid", "senior", "lead", "executive"]
    )
    parser.add_argument("--work-mode", choices=["onsite", "hybrid", "remote"])
    parser.add_argument("--currency", help="ISO code for salaries, e.g. USD")
    parser.add_argument("--review-plan", action="store_true", help="approve the search plan first")
    parser.add_argument("--user", default="local", help="whose saved preferences to use")
    parser.add_argument("--save", type=Path, help="folder to write brief.json/.md and transcript")
    return parser.parse_args(argv)


def answer_pause(pause: dict[str, Any]) -> dict[str, Any]:
    """Collect the user's reply to a pause, shaped like that pause's response schema."""
    if pause["kind"] == "clarify":
        say("\nThe agent needs a few details:")
        answers = []
        for i, q in enumerate(pause["questions"], 1):
            options = f"  [{' / '.join(q['options'])}]" if q["options"] else ""
            answers.append(ask(f"  {i}. {q['question']}{options}\n     > "))
        return {"answers": answers}

    say("\nProposed search plan:\n" + json.dumps(pause["plan"], indent=2))
    while True:
        edited = ask("Enter to approve, or paste an edited plan as one line of JSON:\n> ").strip()
        if not edited:
            # Not {}: LangGraph reads an empty dict as an empty map of interrupt ids,
            # which answers nothing and leaves the run paused.
            return {"plan": None}
        try:
            return {"plan": json.loads(edited)}
        except json.JSONDecodeError as exc:
            say(f"Not valid JSON ({exc.msg}); try again.")


def describe(node: str, change: dict[str, Any] | None) -> str:
    change = change or {}
    if node == "intake":
        r = change["request"]
        return f"{r.role} | {r.location} | {len(change['open_questions'])} open question(s)"
    if node in ("plan_search", "broaden", "review_plan") and "plan" in change:
        p = change["plan"]
        where = p.where or "whole country"
        return f"{p.title_variants} in {where} ({p.country}), last {p.max_days_old}d"
    if node == "fetch":
        calls = change["search_log"]
        return f"{len(calls)} searches, {sum(c.new for c in calls)} new unique postings"
    if node == "screen":
        return f"{len(change['relevant_ids'])} relevant postings"
    if node == "analyse_batch":
        return f"{len(change.get('extractions', []))} postings analysed"
    if node == "compute_stats":
        s = change["stats"]
        return f"{s.relevant} relevant, {s.salary.disclosed} with disclosed pay"
    if node == "write_brief":
        b = change["brief"]
        return f"outlook {b.outlook.rating}, {len(b.insights)} insights"
    return "done"


def main(argv: list[str] | None = None) -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    args = parse_args(argv)

    graph = build_graph()
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    context = RunContext(user_id=args.user)
    request = HiringRequest(
        role=args.role,
        location=args.location,
        seniority=args.seniority,
        work_mode=args.work_mode,
        currency=args.currency,
    )
    say(f"$ scout {args.role!r} {args.location!r}" + (" --review-plan" if args.review_plan else ""))
    step: Any = {"request": request, "review_plan": args.review_plan}

    while True:
        try:
            for update in graph.stream(step, config, context=context, stream_mode="updates"):
                for node, change in update.items():
                    if node != "__interrupt__":
                        say(f"[{node}] {describe(node, change)}")
        except ValidationError as exc:
            if not is_invalid_resume(exc):
                raise
            say(f"That reply was not accepted: {exc.errors()[0]['msg']}")
        pending = graph.get_state(config).interrupts
        if not pending:
            break
        step = Command(resume=answer_pause(pending[0].value))

    values = graph.get_state(config).values
    print("\n" + values["brief_markdown"])  # saved separately as brief.md
    if args.save:
        save(args.save, values)


def save(folder: Path, values: dict[str, Any]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "brief.json").write_text(values["brief"].model_dump_json(indent=2), "utf-8")
    (folder / "brief.md").write_text(values["brief_markdown"], "utf-8")
    (folder / "transcript.md").write_text(
        "# Run transcript\n\n```text\n" + "\n".join(transcript) + "\n```\n", "utf-8"
    )
    print(f"Saved brief.json, brief.md and transcript.md to {folder}")


if __name__ == "__main__":
    main()
