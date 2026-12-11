"""The graph state: one typed dict shared by every node.

Nodes return only the fields they change. Fields annotated with a reducer
accumulate (across loop iterations and parallel branches); every other field is
overwritten by the last node that returns it.
"""

import operator
from dataclasses import dataclass
from typing import Annotated, TypedDict

from scout.schemas import (
    QA,
    ClarifyingQuestion,
    HiringRequest,
    MarketBrief,
    MarketStats,
    Posting,
    PostingFeatures,
    SearchCall,
    SearchPlan,
)


def merge_postings(current: dict[str, Posting], new: dict[str, Posting]) -> dict[str, Posting]:
    return {**current, **new}


class ScoutState(TypedDict, total=False):
    # Input
    request: HiringRequest  # what to research; intake rewrites it as answers arrive
    review_plan: bool  # pause for the user to approve the search plan before fetching

    # Clarification loop
    open_questions: list[ClarifyingQuestion]  # questions intake wants answered; [] = clear
    clarifications: Annotated[list[QA], operator.add]  # every question asked and its answer
    clarify_rounds: int  # pauses so far; capped at MAX_CLARIFY_ROUNDS
    assumptions: list[str]  # interpretations intake made without the user stating them

    # Search
    plan: SearchPlan  # current search plan; broaden replaces it
    search_log: Annotated[list[SearchCall], operator.add]  # every search_jobs call made
    postings: Annotated[dict[str, Posting], merge_postings]  # by Adzuna id, deduplicated
    relevant_ids: list[str]  # postings that are the requested role (drives "enough?")
    broadens: int  # broadened searches so far; capped at MAX_BROADENS

    # Analysis
    extractions: Annotated[list[PostingFeatures], operator.add]  # from parallel batches
    stats: MarketStats  # every number the brief may quote

    # Output
    brief: MarketBrief  # the structured brief (also saved as JSON)
    brief_markdown: str  # the same brief, rendered for people

    # Run notes
    notes: Annotated[list[str], operator.add]  # warnings and decisions for the brief's run notes


@dataclass
class RunContext:
    """Run-scoped values passed with every invoke/stream call; never stored in state."""

    user_id: str = "anonymous"  # whose long-term preferences (Store) to read and write


class BatchTask(TypedDict):
    """Input of one parallel analyse_batch run, sent by the router with Send."""

    role: str
    batch: list[Posting]
