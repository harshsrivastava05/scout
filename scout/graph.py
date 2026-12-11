"""The agent's graph: nodes, the routing decisions between them, and persistence.

intake --(unclear)--> clarify --(answers)--> intake
   \\--(clear)--> plan_search --(review on)--> review_plan --> fetch
                              \\--(review off)----------------> fetch
fetch --> screen --(too few, broadens left)--> broaden --> fetch
                 \\--(enough, or broadens used up)--> analyse_batch x N (parallel, Send)
                 \\--(no relevant postings)-------------------------------------+
analyse_batch --> compute_stats <-----------------------------------------------+
"""

from inspect import isclass
from itertools import batched
from typing import Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send
from pydantic import BaseModel

from scout import schemas
from scout.config import ANALYSIS_BATCH, MAX_BROADENS, MAX_CLARIFY_ROUNDS, MIN_RELEVANT_POSTINGS
from scout.nodes import (
    analyse_batch,
    broaden,
    clarify,
    compute_stats,
    fetch,
    intake,
    plan_search,
    review_plan,
    screen,
)
from scout.state import BatchTask, ScoutState

# --- Routing decisions (pure functions of state) -------------------------------------


def route_after_intake(state: ScoutState) -> Literal["clarify", "plan_search"]:
    """Decision 1, "request clear?": ask while questions remain, at most MAX_CLARIFY_ROUNDS."""
    if state.get("open_questions") and state.get("clarify_rounds", 0) < MAX_CLARIFY_ROUNDS:
        return "clarify"
    return "plan_search"


def route_after_plan(state: ScoutState) -> Literal["review_plan", "fetch"]:
    return "review_plan" if state.get("review_plan") else "fetch"


def route_after_screen(state: ScoutState) -> Literal["broaden", "compute_stats"] | list[Send]:
    """Decision 2, "enough postings?": broaden at most MAX_BROADENS times, then continue.

    Continuing fans out one analyse_batch run per ANALYSIS_BATCH relevant postings; they
    run in parallel and their results merge through the `extractions` reducer.
    """
    relevant = state.get("relevant_ids", [])
    if len(relevant) < MIN_RELEVANT_POSTINGS and state.get("broadens", 0) < MAX_BROADENS:
        return "broaden"
    if not relevant:
        return "compute_stats"
    postings, role = state["postings"], state["request"].role
    return [
        Send("analyse_batch", BatchTask(role=role, batch=list(chunk)))
        for chunk in batched((postings[i] for i in relevant), ANALYSIS_BATCH)
    ]


# --- Assembly ------------------------------------------------------------------------


def _checkpoint_serializer() -> JsonPlusSerializer:
    """Only our own schema types may be rebuilt from checkpoints (plus LangGraph's safe set)."""
    own_models = [
        obj
        for obj in vars(schemas).values()
        if isclass(obj) and issubclass(obj, BaseModel) and obj.__module__ == schemas.__name__
    ]
    return JsonPlusSerializer(allowed_msgpack_modules=own_models)


def build_graph(checkpointer: BaseCheckpointSaver | None = None) -> CompiledStateGraph:
    builder = StateGraph(ScoutState)
    for node in (intake, clarify, plan_search, review_plan, fetch, screen, broaden, compute_stats):
        builder.add_node(node.__name__, node)
    builder.add_node("analyse_batch", analyse_batch, input_schema=BatchTask)

    builder.add_edge(START, "intake")
    builder.add_conditional_edges("intake", route_after_intake)
    builder.add_edge("clarify", "intake")
    builder.add_conditional_edges("plan_search", route_after_plan)
    builder.add_edge("review_plan", "fetch")
    builder.add_edge("fetch", "screen")
    builder.add_conditional_edges(
        "screen", route_after_screen, ["broaden", "analyse_batch", "compute_stats"]
    )
    builder.add_edge("broaden", "fetch")
    builder.add_edge("analyse_batch", "compute_stats")
    # The brief writer arrives in Phase 4; until then the run ends after the stats.
    builder.add_edge("compute_stats", END)

    return builder.compile(
        checkpointer=checkpointer or InMemorySaver(serde=_checkpoint_serializer())
    )
