"""Graph nodes. Each takes the current state and returns only the fields it changes.

Nodes that pause (`clarify`, `review_plan`) do nothing before `interrupt()`:
LangGraph re-runs a node from the top when it resumes.
"""

import logging
from datetime import UTC, datetime
from itertools import batched

import httpx
from langchain_core.messages import ToolCall, ToolMessage
from langgraph.config import get_stream_writer
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from scout import brief, fx, prompts
from scout.adzuna import search_jobs
from scout.config import (
    MAX_BROADENS,
    MAX_CALLS_PER_FETCH,
    MAX_CLARIFY_ROUNDS,
    MAX_FETCH_TURNS,
    MIN_RELEVANT_POSTINGS,
    SCREEN_CHUNK,
)
from scout.llm import chat_model, structured
from scout.schemas import (
    MARKETS,
    QA,
    BatchExtraction,
    BriefDraft,
    ClarifyAnswers,
    HiringRequest,
    IntakeResult,
    PlanReview,
    Posting,
    PostingFeatures,
    Screening,
    SearchCall,
    SearchPlan,
)
from scout.state import BatchTask, RunContext, ScoutState
from scout.stats import convert_salary, market_stats

logger = logging.getLogger(__name__)


# --- Request and clarification -------------------------------------------------------


def intake(state: ScoutState, runtime: Runtime[RunContext]) -> dict:
    """Normalise the request and list what is still ambiguous."""
    final_round = state.get("clarify_rounds", 0) >= MAX_CLARIFY_ROUNDS
    messages = prompts.intake(
        state["request"], state.get("clarifications", []), final_round=final_round
    )
    result = structured(IntakeResult).invoke(messages)
    assumptions = list(result.assumptions)
    request = remember_currency(runtime, result.request, assumptions)
    return {"request": request, "open_questions": result.questions, "assumptions": assumptions}


def remember_currency(
    runtime: Runtime[RunContext], request: HiringRequest, assumptions: list[str]
) -> HiringRequest:
    """Long-term memory: save a currency the user asks for; reuse it on later runs."""
    if runtime.store is None:
        return request
    user_id = getattr(runtime.context, "user_id", None) or "anonymous"
    namespace, key = ("users", user_id), "preferences"
    saved = runtime.store.get(namespace, key)
    preferences = dict(saved.value) if saved else {}
    if request.currency:
        if preferences.get("currency") != request.currency:
            runtime.store.put(namespace, key, {**preferences, "currency": request.currency})
        return request
    if currency := preferences.get("currency"):
        assumptions.append(f"Pay is shown in {currency}, your saved currency preference.")
        return request.model_copy(update={"currency": currency})
    return request


def clarify(state: ScoutState) -> dict:
    """Pause #1: show the questions, resume with the user's answers."""
    questions = state["open_questions"]
    reply: ClarifyAnswers = interrupt(
        {"kind": "clarify", "questions": [q.model_dump() for q in questions]},
        response_schema=ClarifyAnswers,
    )
    answers = reply.answers + [""] * len(questions)  # unanswered questions stay explicit
    return {
        "clarifications": [
            QA(question=q.question, answer=a or "(no answer)")
            for q, a in zip(questions, answers, strict=False)
        ],
        "clarify_rounds": state.get("clarify_rounds", 0) + 1,
        "open_questions": [],
    }


# --- Search plan ---------------------------------------------------------------------


def plan_search(state: ScoutState) -> dict:
    messages = prompts.plan(
        state["request"], state.get("clarifications", []), state.get("assumptions", [])
    )
    return {"plan": structured(SearchPlan).invoke(messages)}


def review_plan(state: ScoutState) -> dict:
    """Pause #2 (optional): the user approves the plan or sends an edited one."""
    current = state["plan"]
    reply: PlanReview = interrupt(
        {"kind": "review_plan", "plan": current.model_dump()}, response_schema=PlanReview
    )
    if reply.plan is None or reply.plan == current:
        return {}
    change = describe_plan_change(current, reply.plan)
    return {"plan": reply.plan, "notes": [f"User edited the search plan: {change}."]}


def describe_plan_change(old: SearchPlan, new: SearchPlan) -> str:
    changes = []
    if new.country != old.country:
        changes.append(f"market {old.country} -> {new.country}")
    if new.where != old.where:
        changes.append(
            f"location '{old.where or 'whole country'}' -> '{new.where or 'whole country'}'"
        )
    if added := [t for t in new.title_variants if t not in old.title_variants]:
        changes.append("added titles " + ", ".join(added))
    if removed := [t for t in old.title_variants if t not in new.title_variants]:
        changes.append("removed titles " + ", ".join(removed))
    if new.max_days_old != old.max_days_old:
        changes.append(f"posted within {old.max_days_old} -> {new.max_days_old} days")
    if new.target_postings != old.target_postings:
        changes.append(f"target {old.target_postings} -> {new.target_postings} postings")
    return "; ".join(changes) or "no change"


# --- Fetching and screening ----------------------------------------------------------


def fetch(state: ScoutState) -> dict:
    """Let the model drive search_jobs (queries, pages) within a fixed call budget.

    The model only sees one-line summaries; postings go straight into state via the
    tool's artifact, deduplicated by fingerprints against everything already held.
    """
    plan, known = state["plan"], state.get("postings", {})
    seen = {key for p in known.values() for key in p.fingerprints}
    found: dict[str, Posting] = {}
    calls: list[SearchCall] = []
    notes: list[str] = []
    progress = get_stream_writer()  # live events for the UI (stream_mode="custom")

    def run(call: ToolCall) -> ToolMessage:
        args = call["args"]
        query = (
            f"'{args.get('what')}' in {args.get('where') or 'whole country'} "
            f"({args.get('country')}), page {args.get('page', 1)}"
        )
        if len(calls) >= MAX_CALLS_PER_FETCH:
            return ToolMessage(
                "error: search budget for this step is used up", tool_call_id=call["id"]
            )
        try:
            message = search_jobs.invoke({**call, "type": "tool_call"})
        except Exception as exc:  # invalid arguments from the model
            message = ToolMessage(f"error: {exc}", tool_call_id=call["id"], artifact=[])
        new = 0
        for posting in message.artifact or []:
            if seen.isdisjoint(posting.fingerprints):
                seen.update(posting.fingerprints)
                found[posting.id] = posting
                new += 1
        error = message.content if str(message.content).startswith("error") else None
        calls.append(
            SearchCall(query=query, returned=len(message.artifact or []), new=new, error=error)
        )
        progress(
            {
                "kind": "search",
                **calls[-1].model_dump(),
                "unique": len(known) + len(found),
                "target": plan.target_postings,
            }
        )
        message.content = (
            f"{message.content}; {new} new, {len(known) + len(found)} unique so far "
            f"(target {plan.target_postings})"
        )
        return message

    try:
        model = chat_model(fast=True).bind_tools([search_jobs])
        messages = prompts.fetch(plan, len(known), state.get("search_log", []))
        for _ in range(MAX_FETCH_TURNS):
            reply = model.invoke(messages)
            messages.append(reply)
            if not reply.tool_calls:
                break
            messages.extend(run(call) for call in reply.tool_calls)
            if len(known) + len(found) >= plan.target_postings or len(calls) >= MAX_CALLS_PER_FETCH:
                break
    except Exception:
        logger.exception("Search model failed")

    if not calls:  # model failed or made no calls: run the plan's queries directly
        notes.append("The search model made no tool calls; ran the plan's queries directly.")
        for i, title in enumerate(plan.title_variants):
            args = {
                "what": title,
                "where": plan.where,
                "country": plan.country,
                "max_days_old": plan.max_days_old,
            }
            run(ToolCall(name="search_jobs", args=args, id=f"plan-{i}"))

    if calls and all(c.error for c in calls):
        notes.append(f"Every job search in this round failed (last error: {calls[-1].error}).")
    return {"postings": found, "search_log": calls, "notes": notes}


def screen(state: ScoutState) -> dict:
    """Keep postings that are actually the requested role (titles only, cheap model)."""
    # ponytail: re-screens all postings after each broaden; cache verdicts by id if costly.
    postings = list(state.get("postings", {}).values())
    relevant: list[str] = []
    notes: list[str] = []
    for chunk in batched(postings, SCREEN_CHUNK):
        try:
            picked = structured(Screening, fast=True).invoke(
                prompts.screen(state["request"], chunk)
            )
            relevant += [chunk[i].id for i in sorted(set(picked.relevant)) if 0 <= i < len(chunk)]
        except Exception:
            logger.exception("Relevance screening failed")
            relevant += [p.id for p in chunk]
            notes.append(
                f"Relevance screening failed for {len(chunk)} postings; kept them unscreened."
            )
    return {"relevant_ids": relevant, "notes": notes}


def broaden(state: ScoutState) -> dict:
    """Widen location, titles or recency after too few relevant postings."""
    current, attempt = state["plan"], state.get("broadens", 0) + 1
    relevant = len(state.get("relevant_ids", []))
    messages = prompts.broaden(
        state["request"],
        current,
        relevant,
        MIN_RELEVANT_POSTINGS,
        state.get("search_log", []),
        attempt,
    )
    try:
        wider = (
            structured(SearchPlan).invoke(messages).model_copy(update={"country": current.country})
        )
    except Exception:
        logger.exception("Broadening model failed")
        wider = current
    if wider == current:  # model failed or changed nothing: widen deterministically
        wider = _widen(current)
    change = describe_plan_change(current, wider)
    note = (
        f"Found {relevant} relevant postings (need {MIN_RELEVANT_POSTINGS}); "
        f"broadened the search ({attempt}/{MAX_BROADENS}): {change}."
    )
    return {"plan": wider, "broadens": attempt, "notes": [note]}


def _widen(plan: SearchPlan) -> SearchPlan:
    if plan.max_days_old < 90:
        return plan.model_copy(update={"max_days_old": min(90, plan.max_days_old * 2)})
    return plan.model_copy(update={"where": ""})


# --- Analysis ------------------------------------------------------------------------


def analyse_batch(task: BatchTask) -> dict:
    """Read skills, seniority and work mode out of one batch (runs in parallel via Send)."""
    batch = task["batch"]
    try:
        result = structured(BatchExtraction, fast=True).invoke(prompts.extract(task["role"], batch))
    except Exception:
        logger.exception("Extraction failed for a batch of %d postings", len(batch))
        note = (
            f"Skill extraction failed for {len(batch)} postings; they are left out of skill counts."
        )
        return {"notes": [note]}

    by_line = {e.line: e for e in result.postings if 0 <= e.line < len(batch)}  # last one wins
    features = [
        PostingFeatures(posting_id=batch[line].id, **e.model_dump(exclude={"line"}))
        for line, e in sorted(by_line.items())
    ]
    return {"extractions": features}


def compute_stats(state: ScoutState) -> dict:
    """Aggregate the market numbers in plain Python; the fan-in point after the batches."""
    plan, postings = state["plan"], state.get("postings", {})
    relevant = [postings[i] for i in state.get("relevant_ids", [])]
    stats = market_stats(
        relevant,
        state.get("extractions", []),
        market=plan.country,
        currency=MARKETS[plan.country][1],
        fetched=len(postings),
        now=datetime.now(UTC),
        role=state["request"].role,
    )
    notes = []
    local, wanted = stats.salary.currency, state["request"].currency
    if wanted and wanted != local and stats.salary.disclosed:
        try:
            rate = fx.get_rate(local, wanted)
            salary = convert_salary(stats.salary, wanted, rate.rate, rate.date)
            stats = stats.model_copy(update={"salary": salary})
        except (httpx.HTTPError, KeyError, ValueError):
            logger.exception("Currency conversion %s -> %s failed", local, wanted)
            notes.append(f"Could not convert pay to {wanted}; figures are in {local}.")
    return {"stats": stats, "notes": notes}


def write_brief(state: ScoutState) -> dict:
    """LLM writes the words from a FACTS block; Python checks figures and fills the rest."""
    stats, now = state["stats"], datetime.now(UTC)
    plan = state["plan"]
    facts = brief.facts_block(
        stats,
        state["request"],
        now.date(),
        plan.max_days_old,
        broadened_to=plan if state.get("broadens") else None,
    )
    draft, notes = None, []
    if not stats.relevant:
        notes.append("No relevant postings were found, so the brief reports that instead.")
    else:
        try:
            messages = prompts.write_brief(facts)
            draft = structured(BriefDraft).invoke(messages)
            if figures := brief.unverified_figures(draft, facts):
                fix = prompts.fix_figures(draft.model_dump_json(), figures)
                draft = structured(BriefDraft).invoke(messages + fix)
        except Exception:
            logger.exception("Brief writer failed")
            notes.append("The brief writer failed; this brief was built from the statistics alone.")
    result = brief.build_brief(draft, state, facts, now, notes)
    return {"brief": result, "brief_markdown": brief.render_markdown(result)}
