"""A whole run with the LLM and Adzuna faked: pause, bad reply, resume, plan edit,
broaden cap, parallel batch analysis and stats."""

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableLambda
from langgraph.types import Command
from pydantic import ValidationError

from scout import adzuna, nodes
from scout import graph as graph_module
from scout.config import MAX_BROADENS
from scout.graph import build_graph
from scout.schemas import (
    QA,
    BatchExtraction,
    ClarifyingQuestion,
    HiringRequest,
    IntakeResult,
    PostingExtraction,
    Screening,
    SearchPlan,
)

PLAN = SearchPlan(country="us", where="Texas", title_variants=["Software Engineer"])
QUESTION = ClarifyingQuestion(question="Which kind of engineer?", options=["Software", "Civil"])


def fake_llm_output(schema, *, fast=False):
    def respond(messages):
        text = str(messages)
        if schema is IntakeResult:
            answered = "A: Software" in text
            role = "Software Engineer" if answered else "Engineer"
            return IntakeResult(
                request=HiringRequest(role=role, location="Texas, United States"),
                questions=[] if answered else [QUESTION],
            )
        if schema is SearchPlan:
            return PLAN
        if schema is Screening:
            return Screening(relevant=list(range(200)))  # out-of-range indices are ignored
        if schema is BatchExtraction:  # skills repeat within a posting; counted once
            skills = ["Python", "python", "AWS"]
            return BatchExtraction(
                postings=[PostingExtraction(line=i, skills=skills) for i in range(50)]
            )
        raise AssertionError(f"unexpected schema {schema}")

    return RunnableLambda(respond)


class FakeSearchModel:
    """Searches the first title once per fetch step, then stops."""

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        if isinstance(messages[-1], ToolMessage):
            return AIMessage("Done.")
        args = {"what": "software engineer", "where": "Texas", "country": "us"}
        return AIMessage("", tool_calls=[{"name": "search_jobs", "args": args, "id": "c1"}])


def five_postings(request: httpx.Request) -> httpx.Response:
    results = [
        {
            "id": i,
            "title": "Software Engineer",
            "company": {"display_name": f"Co{i}"},
            "created": "2026-12-01T10:00:00Z",  # datetimes must survive checkpointing
        }
        for i in range(5)
    ]
    return httpx.Response(200, json={"count": 5, "results": results})


@pytest.fixture
def graph(monkeypatch):
    client = adzuna.AdzunaClient(
        "id", "key", backoff=0, transport=httpx.MockTransport(five_postings)
    )
    monkeypatch.setattr(adzuna, "get_client", lambda: client)
    monkeypatch.setattr(nodes, "structured", fake_llm_output)
    monkeypatch.setattr(nodes, "chat_model", lambda fast=False: FakeSearchModel())
    monkeypatch.setattr(graph_module, "ANALYSIS_BATCH", 2)  # 5 postings -> 3 parallel batches
    return build_graph()


def test_ambiguous_request_pauses_resumes_and_respects_limits(graph):
    config = {"configurable": {"thread_id": "t1"}}
    request = HiringRequest(role="Engineer", location="Texas")

    graph.invoke({"request": request, "review_plan": True}, config)
    paused = graph.get_state(config)
    assert paused.next == ("clarify",)
    assert paused.interrupts[0].value["questions"][0]["options"] == ["Software", "Civil"]

    # A malformed reply is rejected and the run stays paused at the same point.
    with pytest.raises(ValidationError):
        graph.invoke(Command(resume={"answers": "not a list"}), config)
    assert graph.get_state(config).next == ("clarify",)

    graph.invoke(Command(resume={"answers": ["Software"]}), config)
    assert graph.get_state(config).next == ("review_plan",)

    edited = PLAN.model_copy(update={"max_days_old": 60}).model_dump()
    graph.invoke(Command(resume={"plan": edited}), config)

    final = graph.get_state(config)
    values = final.values
    assert final.next == ()
    assert values["clarifications"] == [QA(question=QUESTION.question, answer="Software")]
    assert values["request"].role == "Software Engineer"
    # Only 5 postings exist: broadened the maximum number of times, then continued.
    assert values["broadens"] == MAX_BROADENS
    assert len(values["postings"]) == 5  # repeated searches added no duplicates
    assert all(p.created.year == 2026 for p in values["postings"].values())
    assert any("edited the search plan" in n for n in values["notes"])
    assert sum("broadened the search" in n for n in values["notes"]) == MAX_BROADENS

    # Three parallel batches merged: every relevant posting analysed exactly once.
    assert sorted(f.posting_id for f in values["extractions"]) == sorted(values["postings"])
    stats = values["stats"]
    assert (stats.relevant, stats.analysed, stats.market) == (5, 5, "us")
    assert [(c.name, c.count, c.share) for c in stats.skills] == [
        ("Python", 5, 1.0),
        ("AWS", 5, 1.0),
    ]
    assert stats.salary.currency == "USD"


def test_clear_request_runs_without_pausing(graph):
    config = {"configurable": {"thread_id": "t2"}}
    request = HiringRequest(role="Software Engineer", location="Austin")
    graph.invoke(
        {"request": request, "clarifications": [QA(question="q", answer="Software")]}, config
    )
    assert graph.get_state(config).interrupts == ()
    assert graph.get_state(config).next == ()
