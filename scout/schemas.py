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
    def fingerprints(self) -> tuple[str, ...]:
        """Keys that catch one job under several ids: the same title, employer and place
        (re-posted on another board), or the same title, employer and ad text (one ad
        syndicated to many towns, e.g. a hospital's ad listed in 20 nearby suburbs)."""

        def key(*parts: str | None) -> str:
            return "|".join(re.sub(r"[^a-z0-9]", "", (p or "").lower()) for p in parts)

        place = key(self.title, self.company, self.location)
        if len(self.description) < 100:  # too little text to say two ads are the same
            return (place,)
        return place, key(self.title, self.company, self.description)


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


# --- Analysis --------------------------------------------------------------------------


class PostingExtraction(BaseModel):
    """What the LLM reads out of one posting in a batch."""

    line: int = Field(description="Line number of the posting in the batch.")
    skills: list[str] = Field(
        default_factory=list,
        description="Hard skills, tools, technologies, certifications and domain knowledge "
        "the posting asks for, as canonical names ('PostgreSQL', 'Power BI', 'Python'). "
        "At most 12. Skip generic soft skills like 'communication'.",
    )
    seniority: Seniority | None = Field(None, description="Only if the posting makes it clear.")
    work_mode: WorkMode | None = Field(None, description="Only if the posting states it.")

    @field_validator("skills")
    @classmethod
    def _cap_skills(cls, v: list[str]) -> list[str]:
        return _unique_texts(v, 12)


class BatchExtraction(BaseModel):
    postings: list[PostingExtraction] = Field(description="One entry per posting line.")


class PostingFeatures(BaseModel):
    """A PostingExtraction tied back to its posting id; what the graph state stores."""

    posting_id: str
    skills: list[str] = Field(default_factory=list)
    seniority: Seniority | None = None
    work_mode: WorkMode | None = None


class Count(BaseModel):
    name: str
    count: int
    share: float  # count / the denominator named on the parent field


class SalaryStats(BaseModel):
    currency: str
    period: Literal["year"] = "year"
    disclosed: int  # postings whose employer published pay (Adzuna estimates excluded)
    disclosure_share: float  # disclosed / relevant postings
    predicted_excluded: int  # postings with only an Adzuna salary estimate
    converted_hourly: int  # disclosed figures read as hourly and annualised
    converted_monthly: int  # disclosed figures read as monthly and annualised
    p25: float | None = None
    median: float | None = None
    p75: float | None = None
    minimum: float | None = None
    maximum: float | None = None
    evidence_ids: list[str] = Field(default_factory=list)  # postings behind the figures
    converted_from: str | None = None  # set when figures were converted to `currency`
    fx_rate: float | None = None  # 1 unit of converted_from in `currency`
    fx_date: str | None = None  # date of the reference rate


class MarketStats(BaseModel):
    """Every number the brief may quote. Computed in plain Python, never by the LLM."""

    market: str  # Adzuna market code
    fetched: int  # unique postings fetched
    relevant: int  # postings screened as the requested role
    analysed: int  # relevant postings with skill extraction (denominator for skills/mixes)
    median_age_days: float | None = None
    posted_last_7_days: int = 0
    posted_last_30_days: int = 0
    distinct_employers: int = 0
    top_employers: list[Count] = Field(default_factory=list)  # share of relevant
    top_titles: list[Count] = Field(default_factory=list)  # share of relevant
    salary: SalaryStats
    skills: list[Count] = Field(default_factory=list)  # share of analysed
    skills_named: int = 0  # analysed postings naming at least one specific skill
    seniority_mix: list[Count] = Field(default_factory=list)  # share of analysed
    work_mode_mix: list[Count] = Field(default_factory=list)  # share of analysed
    contract_mix: list[Count] = Field(default_factory=list)  # share of relevant


# --- Brief -----------------------------------------------------------------------------

Confidence = Literal["High", "Medium", "Low"]
OutlookRating = Literal["Favourable", "Competitive", "Hard to fill"]
Basis = Literal[
    "volume",
    "recency",
    "employers",
    "salary",
    "pay_disclosure",
    "skills",
    "seniority",
    "work_mode",
    "contract",
]


class InsightDraft(BaseModel):
    statement: str = Field(description="One specific finding, quoting figures exactly from FACTS.")
    basis: Basis = Field(description="The FACTS line the finding rests on.")


class BriefDraft(BaseModel):
    """The parts of the brief the LLM writes. Numbers and confidence are added in Python."""

    summary: str = Field(description="2-3 sentences on the market for this role and location.")
    insights: list[InsightDraft] = Field(description="4-7 findings, most useful first.")
    recommended_title: str = Field(description="Job title to advertise.")
    lead_skills: list[str] = Field(description="3-6 skills from FACTS to lead the job ad with.")
    outlook: OutlookRating
    outlook_reason: str = Field(description="One line citing the figures behind the outlook.")


class Insight(BaseModel):
    statement: str
    basis: Basis
    postings: int  # postings behind the finding
    confidence: Confidence


class SalaryBand(BaseModel):
    currency: str
    period: Literal["year"] = "year"
    low: float  # 25th percentile of disclosed pay
    median: float
    high: float  # 75th percentile
    postings: int  # postings with disclosed pay behind the band
    confidence: Confidence


class Recommendations(BaseModel):
    job_title: str
    salary_band: SalaryBand | None  # None when no posting disclosed pay
    lead_skills: list[str]


class Outlook(BaseModel):
    rating: OutlookRating
    reason: str


class SourcePosting(BaseModel):
    id: str
    title: str
    company: str | None
    location: str | None
    posted: str | None  # ISO date
    url: str | None


class RunNotes(BaseModel):
    questions_and_answers: list[QA]
    assumptions: list[str]
    searches: list[str]
    broadened_searches: int
    postings_fetched: int
    postings_relevant: int
    postings_analysed: int
    notes: list[str]


class MarketBrief(BaseModel):
    role: str
    location: str
    market: str
    generated_at: datetime
    summary: str
    outlook: Outlook
    insights: list[Insight]
    recommendations: Recommendations
    stats: MarketStats  # every figure above traces to these numbers
    run_notes: RunNotes
    sources: list[SourcePosting]  # the relevant postings analysed
