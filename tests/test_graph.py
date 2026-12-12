"""Whole runs with the LLM, Adzuna and FX faked: pause, bad reply, resume, plan edit,
broaden cap, parallel batch analysis, stats, the brief and long-term memory."""

import pytest
from fakes import PLAN, QUESTION, install
from langgraph.types import Command
from pydantic import ValidationError

from scout import cli
from scout.config import MAX_BROADENS
from scout.graph import build_graph
from scout.schemas import QA, HiringRequest
from scout.state import RunContext


@pytest.fixture
def graph(monkeypatch):
    install(monkeypatch)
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

    brief = values["brief"]
    assert [i.statement for i in brief.insights] == ["Python appears in 100% of postings."]
    assert any("Dropped a finding" in n for n in brief.run_notes.notes)  # made-up figure
    assert brief.insights[0].postings == 5 and brief.insights[0].confidence == "Low"
    assert brief.recommendations.lead_skills == ["Python", "AWS"]
    assert "Hiring outlook: Competitive" in values["brief_markdown"]


def test_clear_request_runs_without_pausing(graph):
    config = {"configurable": {"thread_id": "t2"}}
    request = HiringRequest(role="Software Engineer", location="Austin")
    graph.invoke(
        {"request": request, "clarifications": [QA(question="q", answer="Software")]}, config
    )
    assert graph.get_state(config).interrupts == ()
    assert graph.get_state(config).next == ()


def test_approving_the_plan_from_the_cli_continues_the_run(graph, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt="": "")  # user presses Enter
    config = {"configurable": {"thread_id": "t3"}}
    request = HiringRequest(role="Software Engineer", location="Austin")
    answered = [QA(question="q", answer="Software")]
    graph.invoke({"request": request, "clarifications": answered, "review_plan": True}, config)

    pause = graph.get_state(config).interrupts[0].value
    graph.invoke(Command(resume=cli.answer_pause(pause)), config)

    assert graph.get_state(config).next == ()
    assert graph.get_state(config).values["plan"] == PLAN


def test_currency_preference_is_remembered_across_runs(graph):
    def run(thread: str, currency: str | None):
        request = HiringRequest(role="Software Engineer", location="Texas", currency=currency)
        answered = {"request": request, "clarifications": [QA(question="q", answer="Software")]}
        config = {"configurable": {"thread_id": thread}}
        graph.invoke(answered, config, context=RunContext(user_id="u1"))
        return graph.get_state(config).values

    first = run("first", "EUR")  # user asks for euros once
    second = run("second", None)  # new run, no currency given

    assert first["brief"].stats.salary.currency == "EUR"
    assert second["request"].currency == "EUR"
    assert any("saved currency preference" in a for a in second["assumptions"])
    pay = second["brief"].stats.salary
    assert (pay.currency, pay.converted_from, pay.fx_rate) == ("EUR", "USD", 0.9)
    assert pay.median == round(120_000 * 0.9)  # USD median of 100k..140k, converted
