"""Adzuna jobs API: a small resilient HTTP client and the `search_jobs` LangChain tool.

Only the raw search endpoint is used. Adzuna's aggregate endpoints (salary
histograms, top companies) are deliberately not used: every market statistic in
the brief is computed by this project from individual postings.
"""

import hashlib
import html
import json
import logging
import re
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from langchain_core.tools import tool
from pydantic import BaseModel, Field, ValidationError

from scout.config import get_settings
from scout.schemas import Country, Posting

logger = logging.getLogger(__name__)

BASE_URL = "https://api.adzuna.com/v1/api/jobs"
PAGE_SIZE = 50
RETRYABLE = {429, 500, 502, 503, 504}
CACHE_TTL = 6 * 3600  # seconds a repeat search reuses the last answer
_now = time.monotonic  # patched in tests


class AdzunaError(Exception):
    """The search failed after retries, or Adzuna rejected the request."""


@dataclass(frozen=True)
class SearchResult:
    postings: list[Posting]
    total: int  # matches Adzuna reports for the query, across all pages


class AdzunaClient:
    def __init__(
        self,
        app_id: str,
        app_key: str,
        *,
        timeout: float = 10.0,
        attempts: int = 3,
        backoff: float = 1.0,
        transport: httpx.BaseTransport | None = None,
        cache_dir: Path | None = None,
        offline: bool = False,
    ) -> None:
        self._auth = {"app_id": app_id, "app_key": app_key}
        self._http = httpx.Client(base_url=BASE_URL, timeout=timeout, transport=transport)
        self._attempts = attempts
        self._backoff = backoff
        # A repeat search within CACHE_TTL costs no quota; after that it is fetched again,
        # since a deployed server runs for days. ponytail: entries are replaced, never
        # evicted; add an LRU bound if it ever serves thousands of distinct searches.
        self._cache: dict[tuple, tuple[float, SearchResult]] = {}
        # ponytail: optional disk copy of raw responses that never expires, so local
        # reruns cost no quota; delete the folder for fresh postings.
        self._cache_dir = cache_dir
        self._offline = offline  # replay saved responses only; never call Adzuna

    def search(
        self, *, country: str, what: str, where: str = "", page: int = 1, max_days_old: int = 30
    ) -> SearchResult:
        key = (country, what.strip().lower(), where.strip().lower(), page, max_days_old)
        cached = self._cache.get(key)
        if cached and _now() - cached[0] < CACHE_TTL:
            return cached[1]

        params: dict[str, Any] = {
            **self._auth,
            "results_per_page": PAGE_SIZE,
            "what": what,
            "max_days_old": max_days_old,
            "content-type": "application/json",
        }
        if where.strip():
            params["where"] = where
        saved = (
            self._cache_dir
            and self._cache_dir / f"{hashlib.sha1(repr(key).encode()).hexdigest()}.json"
        )
        if saved and saved.exists():
            body = json.loads(saved.read_text(encoding="utf-8"))
        elif self._offline:
            raise AdzunaError("offline mode: this search is not in the local cache")
        else:
            body = self._get(f"/{country}/search/{page}", params)
            if saved:
                saved.parent.mkdir(parents=True, exist_ok=True)
                saved.write_text(json.dumps(body), encoding="utf-8")

        raw = body.get("results") or []
        postings = [p for p in map(parse_posting, raw) if p is not None]
        if len(postings) < len(raw):
            logger.warning("Skipped %d malformed Adzuna records", len(raw) - len(postings))
        result = SearchResult(postings, int(body.get("count") or 0))
        self._cache[key] = (_now(), result)
        return result

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        # Error messages never include the URL: it carries the API key.
        problem = "no attempts made"
        for attempt in range(self._attempts):
            if attempt:
                time.sleep(self._backoff * 2 ** (attempt - 1))
            try:
                response = self._http.get(path, params=params)
            except httpx.TimeoutException:
                problem = "timed out"
                continue
            except httpx.TransportError as exc:
                problem = f"network error ({type(exc).__name__})"
                continue
            if response.status_code in RETRYABLE:
                problem = "rate limited" if response.status_code == 429 else "server error"
                problem += f" (HTTP {response.status_code})"
                continue
            if response.is_error:
                raise AdzunaError(f"HTTP {response.status_code}: {response.text[:200]}")
            try:
                return response.json()
            except ValueError:
                problem = "invalid JSON response"
        raise AdzunaError(f"{problem} after {self._attempts} attempts")


def _clean_text(text: str | None) -> str:
    """Adzuna titles and snippets contain HTML tags and entities."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text or "")).split())


def _public_url(url: str | None) -> str | None:
    """Drop Adzuna's utm tags: utm_source is our app id, which has no place in shared briefs."""
    if not url:
        return None
    parts = urlsplit(url)
    kept = [(k, v) for k, v in parse_qsl(parts.query) if not k.startswith("utm_")]
    return urlunsplit(parts._replace(query=urlencode(kept)))


def parse_posting(raw: dict[str, Any]) -> Posting | None:
    """Map one Adzuna result to a Posting; None if the record is unusable."""
    try:
        title = _clean_text(raw.get("title"))
        if not title:
            return None
        return Posting(
            id=str(raw["id"]),
            title=title,
            company=(raw.get("company") or {}).get("display_name"),
            location=(raw.get("location") or {}).get("display_name"),
            created=raw.get("created"),
            salary_min=raw.get("salary_min"),
            salary_max=raw.get("salary_max"),
            salary_is_predicted=str(raw.get("salary_is_predicted", "0")) == "1",
            contract_time=raw.get("contract_time"),
            contract_type=raw.get("contract_type"),
            url=_public_url(raw.get("redirect_url")),
            description=_clean_text(raw.get("description")),
        )
    except (KeyError, TypeError, AttributeError, ValidationError):
        return None


@lru_cache
def get_client() -> AdzunaClient:
    settings = get_settings()
    return AdzunaClient(
        settings.adzuna_app_id,
        settings.adzuna_app_key,
        cache_dir=settings.adzuna_cache_dir,
        offline=settings.adzuna_offline,
    )


class SearchJobsArgs(BaseModel):
    what: str = Field(description="Search keywords, normally one job title, e.g. 'data analyst'.")
    where: str = Field("", description="City or region; empty string for the whole country.")
    country: Country = Field(description="Adzuna market code from the search plan.")
    page: int = Field(1, ge=1, le=5, description="Result page; 50 postings per page.")
    max_days_old: int = Field(30, ge=1, le=90, description="Only postings newer than this.")


@tool(args_schema=SearchJobsArgs, response_format="content_and_artifact")
def search_jobs(
    what: str, country: str, where: str = "", page: int = 1, max_days_old: int = 30
) -> tuple[str, list[Posting]]:
    """Search live job postings on Adzuna, 50 per page.

    Returns a one-line summary; the postings themselves are stored by the agent.
    """
    try:
        result = get_client().search(
            country=country, what=what, where=where, page=page, max_days_old=max_days_old
        )
    except AdzunaError as exc:
        return f"error: {exc}", []
    pages = -(-result.total // PAGE_SIZE)
    summary = f"{len(result.postings)} postings on page {page} of {pages} ({result.total} matches)"
    return summary, result.postings
