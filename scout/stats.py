"""Market statistics, computed in plain Python from postings and per-posting extractions.

Every number the brief may quote is produced here, so each figure traces back to
specific postings. No LLM is involved.
"""

import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from typing import Literal

from scout.config import MIN_RELEVANT_POSTINGS
from scout.schemas import Confidence, Count, MarketStats, Posting, PostingFeatures, SalaryStats

TOP_SKILLS = 15
TOP_EMPLOYERS = 10

# --- Confidence ------------------------------------------------------------------------

MEDIUM_MIN = 10  # below this, one posting moves a share by more than 10 points


def confidence(postings: int, *, mixed: bool = False) -> Confidence:
    """High at >= 30 postings, Medium at 10-29, Low below 10; mixed evidence drops a level."""
    level = 2 if postings >= MIN_RELEVANT_POSTINGS else 1 if postings >= MEDIUM_MIN else 0
    return ("Low", "Medium", "High")[max(0, level - mixed)]


def salary_spread_is_wide(salary: SalaryStats) -> bool:
    """Mixed pay evidence: the middle 50% of salaries spans more than the median itself."""
    if salary.median is None or salary.p25 is None or salary.p75 is None:
        return False
    return salary.p75 - salary.p25 > salary.median


# --- Salary ----------------------------------------------------------------------------

HOURS_PER_YEAR = 2080
# Adzuna gives no pay period. Disclosed figures below (hourly_max, monthly_max), in local
# currency, are read as hourly / monthly pay and annualised.
# ponytail: magnitude heuristic; misreads unusual cases such as a very low annual wage.
PERIOD_LIMITS: dict[str, tuple[float, float]] = {
    "USD": (200, 10_000),
    "CAD": (200, 10_000),
    "AUD": (200, 12_000),
    "NZD": (200, 12_000),
    "GBP": (150, 8_000),
    "EUR": (150, 8_000),
    "CHF": (250, 15_000),
    "SGD": (200, 20_000),
    "INR": (1_000, 100_000),
    "PLN": (300, 40_000),
    "BRL": (300, 50_000),
    "MXN": (1_000, 150_000),
    "ZAR": (1_000, 120_000),
}
DEFAULT_LIMITS = (200, 10_000)

PayPeriod = Literal["annual", "monthly", "hourly"]


def annual_salary(posting: Posting, currency: str) -> tuple[float, PayPeriod] | None:
    """Employer-disclosed pay as an annual figure; None if there is none to use."""
    if posting.salary_is_predicted:  # Adzuna's estimate, not the employer's
        return None
    values = [v for v in (posting.salary_min, posting.salary_max) if v and v > 0]
    if not values:
        return None
    amount = sum(values) / len(values)  # midpoint of the advertised range
    hourly_max, monthly_max = PERIOD_LIMITS.get(currency, DEFAULT_LIMITS)
    if amount < hourly_max:
        return amount * HOURS_PER_YEAR, "hourly"
    if amount < monthly_max:
        return amount * 12, "monthly"
    return amount, "annual"


def salary_stats(postings: Sequence[Posting], currency: str) -> SalaryStats:
    annual: dict[str, float] = {}
    bases: Counter[str] = Counter()
    for posting in postings:
        result = annual_salary(posting, currency)
        if result is not None:
            annual[posting.id] = result[0]
            bases[result[1]] += 1

    values = sorted(annual.values())
    quartiles = _quartiles(values)
    return SalaryStats(
        currency=currency,
        disclosed=len(values),
        disclosure_share=_share(len(values), len(postings)),
        predicted_excluded=sum(p.salary_is_predicted for p in postings),
        converted_hourly=bases["hourly"],
        converted_monthly=bases["monthly"],
        p25=quartiles[0] if quartiles else None,
        median=quartiles[1] if quartiles else None,
        p75=quartiles[2] if quartiles else None,
        minimum=values[0] if values else None,
        maximum=values[-1] if values else None,
        evidence_ids=list(annual),
    )


def _quartiles(values: Sequence[float]) -> tuple[float, float, float] | None:
    if not values:
        return None
    if len(values) == 1:
        return values[0], values[0], values[0]
    p25, median, p75 = statistics.quantiles(values, n=4, method="inclusive")
    return round(p25), round(median), round(p75)


def convert_salary(salary: SalaryStats, currency: str, rate: float, rate_date: str) -> SalaryStats:
    """Express the pay figures in another currency at a given reference rate."""

    def convert(value: float | None) -> float | None:
        return None if value is None else round(value * rate)

    return salary.model_copy(
        update={
            "currency": currency,
            "p25": convert(salary.p25),
            "median": convert(salary.median),
            "p75": convert(salary.p75),
            "minimum": convert(salary.minimum),
            "maximum": convert(salary.maximum),
            "converted_from": salary.currency,
            "fx_rate": rate,
            "fx_date": rate_date,
        }
    )


# --- Skills ----------------------------------------------------------------------------

# Spelling variants -> one canonical name. Keys are skill_key() forms.
SKILL_ALIASES = {
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "js": "JavaScript",
    "javascript": "JavaScript",
    "ts": "TypeScript",
    "typescript": "TypeScript",
    "node": "Node.js",
    "nodejs": "Node.js",
    "react": "React",
    "reactjs": "React",
    "golang": "Go",
    "k8s": "Kubernetes",
    "kubernetes": "Kubernetes",
    "aws": "AWS",
    "amazonwebservices": "AWS",
    "gcp": "Google Cloud",
    "googlecloud": "Google Cloud",
    "googlecloudplatform": "Google Cloud",
    "azure": "Azure",
    "microsoftazure": "Azure",
    "excel": "Excel",
    "msexcel": "Excel",
    "microsoftexcel": "Excel",
    "advancedexcel": "Excel",
    "powerbi": "Power BI",
    "microsoftpowerbi": "Power BI",
    "ml": "Machine Learning",
    "machinelearning": "Machine Learning",
    "cicd": "CI/CD",
}


def skill_key(name: str) -> str:
    """Comparison form: lowercase, punctuation and spaces removed (keeps C++ and C#)."""
    return re.sub(r"[^a-z0-9+#]", "", name.lower())


def canonical_skill(name: str) -> str:
    return SKILL_ALIASES.get(skill_key(name), name.strip())


def _stems(text: str) -> set[str]:
    return {word[:4] for word in re.findall(r"[a-z0-9+#]+", text.lower())}


def restates_role(skill: str, role: str) -> bool:
    """ "Data Analytics" for a Data Analyst: every word of the skill is already in the title."""
    stems = _stems(skill)
    return bool(stems) and stems <= _stems(role)


def posting_skills(features: PostingFeatures, role: str = "") -> dict[str, str]:
    """One posting's skills by comparison key, canonical names, title restatements dropped."""
    names = (canonical_skill(name) for name in features.skills)
    return {skill_key(n): n for n in names if skill_key(n) and not restates_role(n, role)}


def count_skills(
    features: Sequence[PostingFeatures], top: int = TOP_SKILLS, role: str = ""
) -> list[Count]:
    """Most requested skills: each counted once per posting, spelling variants merged."""
    per_posting = (posting_skills(f, role) for f in features)
    mentions = (name for skills in per_posting for name in skills.values())
    return _tally(mentions, len(features), top, key=skill_key)


# --- Employers -------------------------------------------------------------------------

LEGAL_SUFFIX = re.compile(
    r"\b(inc|incorporated|llc|llp|ltd|limited|plc|corp|corporation|co|company|pvt|private|gmbh)\b"
)


def employer_key(name: str) -> str:
    """Comparison form: "Johnson & Johnson" and "Johnson and Johnson, Inc." are one employer."""
    text = re.sub(r"[^\w\s]", " ", name.lower().replace("&", " and "))
    return " ".join(LEGAL_SUFFIX.sub(" ", text).split()) or name.lower()


# --- Demand ----------------------------------------------------------------------------


def recency(postings: Sequence[Posting], now: datetime) -> tuple[float | None, int, int]:
    """Median posting age in days, and how many were posted in the last 7 / 30 days."""
    ages = [(now - _aware(p.created)).total_seconds() / 86_400 for p in postings if p.created]
    if not ages:
        return None, 0, 0
    return round(statistics.median(ages), 1), sum(a <= 7 for a in ages), sum(a <= 30 for a in ages)


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


# --- Assembly --------------------------------------------------------------------------


def market_stats(
    relevant: Sequence[Posting],
    features: Sequence[PostingFeatures],
    *,
    market: str,
    currency: str,
    fetched: int,
    now: datetime,
    role: str = "",
) -> MarketStats:
    ids = {p.id for p in relevant}
    features = [f for f in features if f.posting_id in ids]
    median_age, last_7, last_30 = recency(relevant, now)
    employers = _tally((p.company for p in relevant), len(relevant), key=employer_key)
    return MarketStats(
        market=market,
        fetched=fetched,
        relevant=len(relevant),
        analysed=len(features),
        median_age_days=median_age,
        posted_last_7_days=last_7,
        posted_last_30_days=last_30,
        distinct_employers=len(employers),
        top_employers=employers[:TOP_EMPLOYERS],
        top_titles=_tally((p.title for p in relevant), len(relevant), TOP_EMPLOYERS),
        salary=salary_stats(relevant, currency),
        skills=count_skills(features, role=role),
        skills_named=sum(bool(posting_skills(f, role)) for f in features),
        seniority_mix=_tally((f.seniority for f in features), len(features)),
        work_mode_mix=_tally((f.work_mode for f in features), len(features)),
        contract_mix=_tally((p.contract_time for p in relevant), len(relevant)),
    )


def _tally(
    values: Iterable[str | None],
    denominator: int,
    top: int | None = None,
    key: Callable[[str], str] = str.lower,
) -> list[Count]:
    """Count values case-insensitively (or by `key`), showing each by its best spelling:
    the most capitalised ("Data Visualization" over "Data visualization"), then the commonest."""
    counts: Counter[str] = Counter()
    spellings: dict[str, Counter[str]] = defaultdict(Counter)
    for value in values:
        text = (value or "").strip()
        if text and (k := key(text)):
            counts[k] += 1
            spellings[k][text] += 1
    return [
        Count(
            name=max(spellings[k].items(), key=_display_rank)[0],
            count=n,
            share=_share(n, denominator),
        )
        for k, n in counts.most_common(top)
    ]


def _display_rank(spelling: tuple[str, int]) -> tuple[float, int]:
    text, uses = spelling
    words = text.split()
    return sum(word[:1].isupper() for word in words) / max(1, len(words)), uses


def _share(part: int, whole: int) -> float:
    return round(part / whole, 3) if whole else 0.0
