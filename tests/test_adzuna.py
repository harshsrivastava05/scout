import httpx
import pytest

from scout import adzuna
from scout.adzuna import AdzunaClient, AdzunaError, search_jobs

RAW = {
    "id": 101,
    "title": "<strong>Data</strong> Analyst",
    "company": {"display_name": "Acme"},
    "location": {"display_name": "Bangalore, Karnataka"},
    "created": "2026-12-01T10:00:00Z",
    "salary_min": 600000,
    "salary_max": 900000,
    "salary_is_predicted": "1",
    "redirect_url": "https://www.adzuna.in/details/101",
    "description": "SQL &amp; Python",
}


def client_with(handler) -> tuple[AdzunaClient, list[httpx.Request]]:
    calls: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(len(calls))

    return AdzunaClient("id", "key", backoff=0, transport=httpx.MockTransport(record)), calls


def test_retries_rate_limit_then_parses_results():
    client, calls = client_with(
        lambda n: (
            httpx.Response(429)
            if n == 1
            else httpx.Response(200, json={"count": 2, "results": [RAW, {"title": "no id"}]})
        )
    )

    result = client.search(country="in", what="data analyst", where="Bangalore")

    assert len(calls) == 2
    assert calls[1].url.params["where"] == "Bangalore"
    assert result.total == 2 and len(result.postings) == 1  # malformed record skipped
    posting = result.postings[0]
    assert posting.id == "101" and posting.title == "Data Analyst"
    assert posting.description == "SQL & Python"
    assert posting.salary_is_predicted is True


def test_client_errors_are_not_retried():
    client, calls = client_with(lambda n: httpx.Response(401, text="AUTH_FAIL"))

    with pytest.raises(AdzunaError, match="HTTP 401"):
        client.search(country="us", what="engineer")
    assert len(calls) == 1


def test_identical_searches_hit_the_cache():
    client, calls = client_with(lambda n: httpx.Response(200, json={"count": 0, "results": []}))

    client.search(country="gb", what="Nurse", where="London")
    client.search(country="gb", what="nurse ", where="london")

    assert len(calls) == 1


def test_a_cached_search_is_fetched_again_once_it_is_stale(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(adzuna, "_now", lambda: clock[0])
    client, calls = client_with(lambda n: httpx.Response(200, json={"count": 0, "results": []}))

    client.search(country="in", what="nurse")
    clock[0] = adzuna.CACHE_TTL - 1
    client.search(country="in", what="nurse")
    assert len(calls) == 1
    clock[0] = adzuna.CACHE_TTL + 1
    client.search(country="in", what="nurse")
    assert len(calls) == 2


def test_disk_cache_survives_a_new_client(tmp_path):
    def offline(request):
        raise AssertionError("should have been served from disk")

    first = AdzunaClient(
        "id",
        "key",
        cache_dir=tmp_path,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"count": 1, "results": [RAW]})
        ),
    )
    second = AdzunaClient("id", "key", cache_dir=tmp_path, transport=httpx.MockTransport(offline))

    first.search(country="in", what="Data Analyst", where="Bangalore")
    again = second.search(country="in", what="data analyst", where="Bangalore")

    assert [p.id for p in again.postings] == ["101"] and again.total == 1
    assert "key" not in next(tmp_path.iterdir()).read_text()  # the API key is never saved


def test_offline_mode_replays_saved_searches_and_never_calls_adzuna(tmp_path):
    def offline(request):
        raise AssertionError("offline mode must not call Adzuna")

    online = AdzunaClient(
        "id",
        "key",
        cache_dir=tmp_path,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"count": 1, "results": [RAW]})
        ),
    )
    online.search(country="in", what="Data Analyst", where="Bangalore")
    replay = AdzunaClient(
        "id", "key", cache_dir=tmp_path, offline=True, transport=httpx.MockTransport(offline)
    )

    assert replay.search(country="in", what="data analyst", where="Bangalore").total == 1
    with pytest.raises(AdzunaError, match="offline mode"):
        replay.search(country="in", what="Sommelier", where="Bangalore")


def test_tool_returns_errors_instead_of_raising(monkeypatch):
    client, calls = client_with(lambda n: httpx.Response(503))
    monkeypatch.setattr(adzuna, "get_client", lambda: client)

    call = {"name": "search_jobs", "args": {"what": "x", "country": "in"}, "id": "c1"}
    message = search_jobs.invoke({**call, "type": "tool_call"})

    assert len(calls) == 3  # all attempts used
    assert message.content.startswith("error: server error")
    assert "key" not in message.content  # the API key never leaks into model-visible text
    assert message.artifact == []


def test_posting_fingerprint_ignores_case_and_punctuation():
    a = adzuna.parse_posting(RAW)
    b = adzuna.parse_posting(
        {**RAW, "id": 202, "title": "DATA ANALYST", "company": {"display_name": "acme."}}
    )
    assert a and b and a.id != b.id and a.fingerprints == b.fingerprints


def test_one_ad_syndicated_to_many_towns_has_a_shared_fingerprint():
    ad = "Location: Parma Health Center. Shifts 7a-7p, rotating weekends. " * 3
    a = adzuna.parse_posting({**RAW, "description": ad})
    b = adzuna.parse_posting(
        {**RAW, "id": 303, "description": ad, "location": {"display_name": "Lakewood"}}
    )
    c = adzuna.parse_posting({**RAW, "id": 404, "location": {"display_name": "Lakewood"}})
    assert a and b and c
    assert set(a.fingerprints) & set(b.fingerprints)  # same ad text: one job
    assert not set(a.fingerprints) & set(c.fingerprints)  # short text, other town: two jobs


def test_posting_links_drop_the_app_id_tracking_tags():
    url = "https://www.adzuna.in/details/101?utm_medium=api&utm_source=app123&se=x"
    posting = adzuna.parse_posting({**RAW, "redirect_url": url})
    assert posting and posting.url == "https://www.adzuna.in/details/101?se=x"
