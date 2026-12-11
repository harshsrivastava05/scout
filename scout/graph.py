"""The agent's graph: nodes, the routing decisions between them, and persistence.

intake --(unclear)--> clarify --(answers)--> intake
   \\--(clear)--> plan_search --(review on)--> review_plan --> fetch
                              \\--(review off)----------------> fetch
fetch --> screen --(too few, broadens left)--> broaden --> fetch
                 \\--(enough, or broadens used up)--> analysis
"""

from inspect import isclass
from typing import Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel

from scout import schemas
from scout.config import MAX_BROADENS, MAX_CLARIFY_ROUNDS, MIN_RELEVANT_POSTINGS
from scout.nodes import broaden, clarify, fetch, intake, plan_search, review_plan, screen
from scout.state import ScoutState

# --- Routing decisions (pure functions of state) -------------------------------------


def route_after_intake(state: ScoutState) -> Literal["clarify", "plan_search"]:
    """Decision 1, "request clear?": ask while questions remain, at most MAX_CLARIFY_ROUNDS."""
    if state.get("open_questions") and state.get("clarify_rounds", 0) < MAX_CLARIFY_ROUNDS:
        return "clarify"
    return "plan_search"


def route_after_plan(state: ScoutState) -> Literal["review_plan", "fetch"]:
    return "review_plan" if state.get("review_plan") else "fetch"


def route_after_screen(state: ScoutState) -> Literal["broaden", "analyse"]:
    """Decision 2, "enough postings?": broaden at most MAX_BROADENS times, then continue."""
    enough = len(state.get("relevant_ids", [])) >= MIN_RELEVANT_POSTINGS
    if not enough and state.get("broadens", 0) < MAX_BROADENS:
        return "broaden"
    return "analyse"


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
    for node in (intake, clarify, plan_search, review_plan, fetch, screen, broaden):
        builder.add_node(node.__name__, node)

    builder.add_edge(START, "intake")
    builder.add_conditional_edges("intake", route_after_intake)
    builder.add_edge("clarify", "intake")
    builder.add_conditional_edges("plan_search", route_after_plan)
    builder.add_edge("review_plan", "fetch")
    builder.add_edge("fetch", "screen")
    # Analysis nodes arrive in Phase 3; until then the run ends after screening.
    builder.add_conditional_edges(
        "screen", route_after_screen, {"broaden": "broaden", "analyse": END}
    )
    builder.add_edge("broaden", "fetch")

    return builder.compile(
        checkpointer=checkpointer or InMemorySaver(serde=_checkpoint_serializer())
    )
