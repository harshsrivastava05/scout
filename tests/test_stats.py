from datetime import UTC, datetime, timedelta

from scout.schemas import Posting, PostingFeatures
from scout.stats import (
    annual_salary,
    confidence,
    count_skills,
    market_stats,
    salary_spread_is_wide,
    salary_stats,
)

NOW = datetime(2026, 12, 12, tzinfo=UTC)


def posting(i: int, **fields) -> Posting:
    return Posting(id=str(i), title="Data Analyst", **fields)


def test_salary_period_is_inferred_and_annualised():
    assert annual_salary(posting(1, salary_min=20, salary_max=30), "USD") == (52_000, "hourly")
    assert annual_salary(posting(2, salary_min=50_000), "INR") == (600_000, "monthly")
    assert annual_salary(posting(3, salary_min=800_000, salary_max=1_200_000), "INR") == (
        1_000_000,
        "annual",
    )
    assert annual_salary(posting(4), "USD") is None  # no pay disclosed
    assert annual_salary(posting(5, salary_min=90_000, salary_is_predicted=True), "USD") is None


def test_salary_quartiles_and_disclosure_share():
    disclosed = [posting(i, salary_min=v) for i, v in enumerate([40_000, 50_000, 60_000, 70_000])]
    estimated = posting(10, salary_min=99_000, salary_is_predicted=True)
    silent = posting(11)

    s = salary_stats([*disclosed, posting(4, salary_min=80_000), estimated, silent], "USD")

    assert (s.p25, s.median, s.p75) == (50_000, 60_000, 70_000)
    assert (s.minimum, s.maximum) == (40_000, 80_000)
    assert s.disclosed == 5 and s.predicted_excluded == 1
    assert s.disclosure_share == round(5 / 7, 3)
    assert "10" not in s.evidence_ids and len(s.evidence_ids) == 5


def test_skills_counted_once_per_posting_with_variants_merged():
    features = [
        PostingFeatures(posting_id="1", skills=["Postgres", "PostgreSQL", "SQL"]),
        PostingFeatures(posting_id="2", skills=["postgresql", "MS Excel"]),
        PostingFeatures(posting_id="3", skills=["Excel"]),
        PostingFeatures(posting_id="4", skills=[]),
    ]

    counts = {c.name: (c.count, c.share) for c in count_skills(features)}

    assert counts["PostgreSQL"] == (2, 0.5)  # once per posting, share of all 4 analysed
    assert counts["Excel"] == (2, 0.5)
    assert counts["SQL"] == (1, 0.25)
    assert len(counts) == 3


def test_names_show_their_best_spelling():
    features = [
        PostingFeatures(posting_id=str(i), skills=["Data visualization"]) for i in range(3)
    ] + [PostingFeatures(posting_id="9", skills=["Data Visualization"])]
    assert [(c.name, c.count) for c in count_skills(features)] == [("Data Visualization", 4)]


def test_skills_that_restate_the_title_are_dropped():
    features = [
        PostingFeatures(posting_id="1", skills=["Data Analytics", "Analytics", "SQL"]),
        PostingFeatures(posting_id="2", skills=["Data Analysis", "Data Visualization"]),
    ]
    s = market_stats(
        [posting(1), posting(2)], features, market="in", currency="INR", fetched=2,
        now=NOW, role="Data Analyst",
    )  # fmt: skip
    assert [c.name for c in s.skills] == ["SQL", "Data Visualization"]
    assert s.skills_named == 2


def test_market_stats_on_mixed_postings():
    relevant = [
        posting(1, company="Acme", created=NOW - timedelta(days=2), contract_time="full_time"),
        posting(2, company="ACME", created=NOW - timedelta(days=20)),
        posting(3, company="Globex", created=NOW - timedelta(days=40)),
        posting(4, company="Acme, Inc."),  # one employer, however it is spelled
        posting(5, company="Johnson & Johnson"),
        posting(6, company="Johnson and Johnson"),
    ]
    features = [
        PostingFeatures(posting_id="1", skills=["Python"], seniority="senior"),
        PostingFeatures(posting_id="2", skills=[]),
        PostingFeatures(posting_id="99", skills=["Ignored"]),  # not a relevant posting
    ]

    s = market_stats(relevant, features, market="us", currency="USD", fetched=10, now=NOW)

    assert (s.fetched, s.relevant, s.analysed, s.skills_named) == (10, 6, 2, 1)
    assert (s.median_age_days, s.posted_last_7_days, s.posted_last_30_days) == (20.0, 1, 2)
    assert s.distinct_employers == 3
    assert [(c.name, c.count) for c in s.top_employers[:2]] == [
        ("Acme", 3),
        ("Johnson & Johnson", 2),
    ]
    assert [c.name for c in s.skills] == ["Python"]
    assert s.salary.disclosed == 0 and s.salary.median is None


def test_empty_market_does_not_crash():
    s = market_stats([], [], market="in", currency="INR", fetched=0, now=NOW)
    assert s.relevant == 0 and s.skills == [] and s.salary.disclosure_share == 0.0


def test_confidence_thresholds():
    assert [confidence(n) for n in (30, 29, 10, 9, 0)] == ["High", "Medium", "Medium", "Low", "Low"]
    assert confidence(50, mixed=True) == "Medium"
    assert confidence(5, mixed=True) == "Low"


def test_wide_salary_spread_counts_as_mixed_evidence():
    tight = salary_stats(
        [posting(i, salary_min=v) for i, v in enumerate([90e3, 100e3, 110e3])], "USD"
    )
    wide = salary_stats(
        [posting(i, salary_min=v) for i, v in enumerate([20e3, 60e3, 300e3])], "USD"
    )
    assert not salary_spread_is_wide(tight)
    assert salary_spread_is_wide(wide)
