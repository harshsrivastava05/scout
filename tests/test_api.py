"""The HTTP API end to end, with the LLM, Adzuna and FX faked (see fakes.py)."""

import json

import pytest
from fakes import install
from fastapi.testclient import TestClient

from scout import api, nodes
from scout.schemas import SearchPlan

ENGINEER_TEXAS = {"request": {"role": "Engineer", "location": "Texas"}, "review_plan": True}
SOFTWARE_AUSTIN = {"request": {"role": "Software Engineer", "location": "Austin"}}


@pytest.fixture
def client(monkeypatch):
    install(monkeypatch)
    monkeypatch.delenv("ACCESS_CODE", raising=False)
    return TestClient(api.app)


def read_events(client: TestClient, thread_id: str, last_id: int | None = None) -> list[dict]:
    """Everything the run emits until it goes idle (paused, finished or failed)."""
    headers = {"Last-Event-ID": str(last_id)} if last_id is not None else {}
    body = client.get(f"/api/runs/{thread_id}/events", headers=headers).text
    events = []
    for block in body.split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in fields:
            events.append(
                {"id": int(fields["id"]), "event": fields["event"], **json.loads(fields["data"])}
            )
    return events


def test_a_run_pauses_twice_over_http_and_ends_with_a_brief(client):
    thread_id = client.post("/api/runs", json=ENGINEER_TEXAS).json()["thread_id"]

    first = read_events(client, thread_id)
    assert first[0] == {"id": 0, "event": "step", "node": "intake", "status": "started"}
    assert first[-1]["event"] == "pause" and first[-1]["kind"] == "clarify"

    # A malformed reply is refused, nothing is saved, and the same question comes back.
    client.post(f"/api/runs/{thread_id}/resume", json={"answers": "not a list"})
    refused = read_events(client, thread_id, last_id=first[-1]["id"])
    errors = [e for e in refused if e["event"] == "error"]  # after "clarify started"
    assert len(errors) == 1 and errors[0]["recoverable"] is True
    assert refused[-1]["event"] == "pause" and refused[-1]["kind"] == "clarify"

    client.post(f"/api/runs/{thread_id}/resume", json={"answers": ["Software"]})
    second = read_events(client, thread_id, last_id=refused[-1]["id"])
    assert second[-1]["event"] == "pause" and second[-1]["kind"] == "review_plan"

    client.post(f"/api/runs/{thread_id}/resume", json={"plan": None})  # approve as proposed
    last = read_events(client, thread_id, last_id=second[-1]["id"])
    kinds = {e["event"] for e in last}
    assert "progress" in kinds  # live search events from inside the fetch node
    assert last[-1]["event"] == "brief"
    assert last[-1]["brief"]["role"] == "Software Engineer"
    assert "Hiring outlook" in last[-1]["markdown"]

    # A refresh replays the whole log from the start: same events, same order.
    replay = read_events(client, thread_id)
    assert [e["id"] for e in replay] == list(range(len(replay)))
    assert replay[-1] == last[-1]


def test_resume_is_refused_when_empty_unexpected_or_unknown(client):
    thread_id = client.post("/api/runs", json=ENGINEER_TEXAS).json()["thread_id"]
    read_events(client, thread_id)  # wait for the clarify pause

    assert client.post(f"/api/runs/{thread_id}/resume", json={}).status_code == 422
    assert client.post("/api/runs/nope/resume", json={"plan": None}).status_code == 404
    assert client.get("/api/runs/nope/events").status_code == 404

    clear = {"request": {"role": "Software Engineer", "location": "Austin"}}
    done_id = client.post("/api/runs", json=clear).json()["thread_id"]
    # "Software Engineer" still gets the fake's question, so answer it and finish.
    read_events(client, done_id)
    client.post(f"/api/runs/{done_id}/resume", json={"answers": ["Software"]})
    assert read_events(client, done_id)[-1]["event"] == "brief"
    assert client.post(f"/api/runs/{done_id}/resume", json={"plan": None}).status_code == 409


def test_a_failed_step_is_retried_from_its_checkpoint(client, monkeypatch):
    real, outages = nodes.structured, [RuntimeError("model provider is down")]

    def flaky(schema, **kwargs):  # planning fails once, as a provider outage would
        if schema is SearchPlan and outages:
            raise outages.pop()
        return real(schema, **kwargs)

    monkeypatch.setattr(nodes, "structured", flaky)
    thread_id = client.post("/api/runs", json=SOFTWARE_AUSTIN).json()["thread_id"]
    first = read_events(client, thread_id)  # the fake still asks one question
    client.post(f"/api/runs/{thread_id}/resume", json={"answers": ["Software"]})
    failed = read_events(client, thread_id, last_id=first[-1]["id"])
    assert failed[-1]["event"] == "error" and failed[-1]["recoverable"] is False

    assert client.post(f"/api/runs/{thread_id}/retry").status_code == 202
    retried = read_events(client, thread_id, last_id=failed[-1]["id"])
    started = [e["node"] for e in retried if e["event"] == "step" and e["status"] == "started"]
    assert started[0] == "plan_search"  # intake is not run again
    assert retried[-1]["event"] == "brief"
    assert client.post(f"/api/runs/{thread_id}/retry").status_code == 409  # nothing failed


def test_bad_requests_and_the_access_code(client, monkeypatch):
    assert (
        client.post("/api/runs", json={"request": {"role": "", "location": "x"}}).status_code == 422
    )

    monkeypatch.setenv("ACCESS_CODE", "s3cret")
    assert client.get("/api/health").json()["access_code_required"] is True
    assert client.post("/api/runs", json=ENGINEER_TEXAS).status_code == 401
    ok = client.post("/api/runs", json=ENGINEER_TEXAS, headers={"X-Access-Code": "s3cret"})
    assert ok.status_code == 201
    read_events(client, ok.json()["thread_id"])  # let the background run settle
