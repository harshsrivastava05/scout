"""Fake LLM, Adzuna and FX services shared by the graph and API tests.

The fake LLM answers by schema: an ambiguous "Engineer" request gets one question,
the plan is fixed, every posting is relevant, and the brief draft contains one
made-up figure that the brief writer must drop.
"""

import httpx
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableLambda

from scout import adzuna, fx, nodes
from scout import graph as graph_module
from scout.schemas import (
    BatchExtraction,
    BriefDraft,
    ClarifyingQuestion,
    HiringRequest,
    InsightDraft,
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
            currency = "EUR" if "currency: EUR" in text else None  # keeps what user said
            return IntakeResult(
                request=HiringRequest(
                    role=role, location="Texas, United States", currency=currency
                ),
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
        if schema is BriefDraft:
            return BriefDraft(
                summary="Every posting asks for Python.",
                insights=[
                    InsightDraft(statement="Python appears in 100% of postings.", basis="skills"),
                    InsightDraft(statement="Pay jumped 4,321% this year.", basis="salary"),
                ],
                recommended_title="Software Engineer",
                lead_skills=["python"],
                outlook="Competitive",
                outlook_reason="All postings ask for Python and AWS.",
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
            "salary_min": 100_000 + 10_000 * i,
        }
        for i in range(5)
    ]
    return httpx.Response(200, json={"count": 5, "results": results})


def install(monkeypatch) -> None:
    client = adzuna.AdzunaClient(
        "id", "key", backoff=0, transport=httpx.MockTransport(five_postings)
    )
    monkeypatch.setattr(adzuna, "get_client", lambda: client)
    monkeypatch.setattr(nodes, "structured", fake_llm_output)
    monkeypatch.setattr(nodes, "chat_model", lambda fast=False: FakeSearchModel())
    monkeypatch.setattr(graph_module, "ANALYSIS_BATCH", 2)  # 5 postings -> 3 parallel batches
    monkeypatch.setattr(fx, "get_rate", lambda base, target: fx.FxRate(0.9, "2026-12-11"))
