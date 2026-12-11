"""Typed data the agent passes around: requests, plans, postings and LLM outputs.

Models that are LLM structured outputs carry field descriptions, because those
descriptions are sent to the model as part of the schema. Validators on those
models are lenient (trim, clamp, dedupe) so near-misses are repaired instead of
failing the call.
"""

import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, Field, StringConstraints, field_validator

# Adzuna market code -> (country name, currency). Adzuna reports salaries in local currency.
MARKETS: dict[str, tuple[str, str]] = {
    "at": ("Austria", "EUR"),
    "au": ("Australia", "AUD"),
    "be": ("Belgium", "EUR"),
    "br": ("Brazil", "BRL"),
    "ca": ("Canada", "CAD"),
    "ch": ("Switzerland", "CHF"),
    "de": ("Germany", "EUR"),
    "es": ("Spain", "EUR"),
    "fr": ("France", "EUR"),
    "gb": ("United Kingdom", "GBP"),
    "in": ("India", "INR"),
    "it": ("Italy", "EUR"),
    "mx": ("Mexico", "MXN"),
    "nl": ("Netherlands", "EUR"),
    "nz": ("New Zealand", "NZD"),
    "pl": ("Poland", "PLN"),
    "sg": ("Singapore", "SGD"),
    "us": ("United States", "USD"),
    "za": ("South Africa", "ZAR"),
}
Country = Literal[
    "at", "au", "be", "br", "ca", "ch", "de", "es", "fr", "gb",
    "in", "it", "mx", "nl", "nz", "pl", "sg", "us", "za",
]  # fmt: skip
Seniority = Literal["intern", "junior", "mid", "senior", "lead", "executive"]
WorkMode = Literal["onsite", "hybrid", "remote"]


def _clamp(low: int, high: int):
    """Clamp numeric LLM output into range instead of rejecting it."""
    return BeforeValidator(lambda v: max(low, min(high, int(v))) if v is not None else v)


def _unique_texts(values: list[str], limit: int) -> list[str]:
    seen, out = set(), []
    for value in (v.strip() for v in values):
        if value and value.lower() not in seen:
            seen.add(value.lower())
            out.append(value)
    return out[:limit]


# --- Request and clarification -------------------------------------------------------


class HiringRequest(BaseModel):
    role: str = Field(
        min_length=1, max_length=120, description="Job title as employers advertise it."
    )
    location: str = Field(
        min_length=1,
        max_length=120,
        description="Place to research, specific enough to search, e.g. 'Bangalore, India'.",
    )
    seniority: Seniority | None = Field(None, description="Only if the user stated it.")
    work_mode: WorkMode | None = Field(None, description="Only if the user stated it.")
    currency: str | None = Field(
        None, description="ISO 4217 code, only if the user asked for one, e.g. 'USD'."
    )

    @field_validator("currency", mode="before")
    @classmethod
    def _currency_code(cls, v: object) -> str | None:
        code = str(v).strip().upper() if v else ""
        return code if re.fullmatch(r"[A-Z]{3}", code) else None


class ClarifyingQuestion(BaseModel):
    question: str = Field(description="One short, specific question.")
    options: list[str] = Field(
        default_factory=list, description="2-4 short likely answers, most likely first."
    )

    @field_validator("options")
    @classmethod
    def _cap_options(cls, v: list[str]) -> list[str]:
        return _unique_texts(v, 4)


class IntakeResult(BaseModel):
    request: HiringRequest = Field(description="The request, normalised but not narrowed.")
    questions: list[ClarifyingQuestion] = Field(
        default_factory=list,
        description="0-3 questions; empty when the request is clear enough to search.",
    )
    assumptions: list[str] = Field(
        default_factory=list,
        description="Every interpretation made without the user stating it.",
    )

    @field_validator("questions")
    @classmethod
    def _cap_questions(cls, v: list[ClarifyingQuestion]) -> list[ClarifyingQuestion]:
        return v[:3]


Answer = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]


class ClarifyAnswers(BaseModel):
    """What the user sends back when the agent pauses to ask questions."""

    answers: list[Answer] = Field(max_length=3)


class QA(BaseModel):
    question: str
    answer: str


# --- Search ----------------------------------------------------------------------------


class SearchPlan(BaseModel):
    country: Country = Field(description="Adzuna market code for the location.")
    where: str = Field(
        "",
        max_length=100,
        description="City or region as Adzuna understands it, e.g. 'Bangalore' or 'Texas'. "
        "Empty string searches the whole country.",
    )
    title_variants: list[str] = Field(
        min_length=1,
        description="1-4 job titles employers use for this role, most common first. "
        "No seniority or location words.",
    )
    max_days_old: Annotated[int, _clamp(1, 90), Field(ge=1, le=90)] = Field(
        30, description="Only postings newer than this many days."
    )
    target_postings: Annotated[int, _clamp(20, 250), Field(ge=20, le=250)] = Field(
        150, description="Unique postings to collect: ~150 for big markets, 60-100 for niche."
    )

    @field_validator("title_variants")
    @classmethod
    def _clean_titles(cls, v: list[str]) -> list[str]:
        titles = _unique_texts(v, 4)
        if not titles:
            raise ValueError("at least one job title is required")
        return titles


class PlanReview(BaseModel):
    """What the user sends back when asked to approve the search plan.

    `plan` is omitted (or null) to approve as-is, or holds the edited plan.
    """

    plan: SearchPlan | None = None


class Posting(BaseModel):
    """One job posting, independent of the API it came from."""

    id: str
    title: str
    company: str | None = None
    location: str | None = None
    created: datetime | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_is_predicted: bool = False  # Adzuna's own estimate, not disclosed by the employer
    contract_time: str | None = None  # full_time / part_time
    contract_type: str | None = None  # permanent / contract
    url: str | None = None
    description: str = ""  # Adzuna returns a ~500-character snippet, not the full text

    @property
    def fingerprint(self) -> str:
        """Same job re-posted through several boards gets different ids but one fingerprint."""
        return "|".join(
            re.sub(r"[^a-z0-9]", "", (part or "").lower())
            for part in (self.title, self.company, self.location)
        )


class SearchCall(BaseModel):
    """One search_jobs call, kept for run notes and to guide broadening."""

    query: str
    returned: int = 0
    new: int = 0
    error: str | None = None


class Screening(BaseModel):
    relevant: list[int] = Field(
        description="Line numbers of the postings that are the requested role."
    )
