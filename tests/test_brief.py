from datetime import UTC, datetime

from scout.brief import build_brief, facts_block, render_markdown, unsupported_numbers
from scout.schemas import (
    QA,
    BriefDraft,
    HiringRequest,
    InsightDraft,
    Posting,
    PostingFeatures,
    SearchPlan,
)
from scout.stats import market_stats

NOW = datetime(2026, 12, 12, tzinfo=UTC)
REQUEST = HiringRequest(role="Data Analyst", location="Bangalore, India")
PLAN = SearchPlan(country="in", where="Bangalore", title_variants=["Data Analyst"])


def make_state(n: int) -> dict:
    """n relevant postings; half disclose pay; every one asks for SQL, half for Python."""
    postings = {
        str(i): Posting(
            id=str(i),
            title="Data Analyst",
            company=f"Co{i % 7}",
            created=NOW,
            salary_min=600_000 + 10_000 * i if i % 2 == 0 else None,
            url=f"https://example.com/{i}",
        )
        for i in range(n)
    }
    features = [
        PostingFeatures(posting_id=str(i), skills=["SQL"] + (["Python"] if i % 2 else []))
        for i in range(n)
    ]
    stats = market_stats(
        list(postings.values()), features, market="in", currency="INR", fetched=n, now=NOW
    )
    return {
        "request": REQUEST,
        "plan": PLAN,
        "postings": postings,
        "relevant_ids": list(postings),
        "stats": stats,
        "clarifications": [QA(question="Whole city?", answer="Yes")],
    }


def test_number_check_allows_only_figures_from_facts():
    facts = "PAY: Median INR 850,000; 43% disclose. AS OF: 2026-12-12."
    assert unsupported_numbers("Median pay is INR 850,000 and 43% disclose it.", facts) == []
    assert unsupported_numbers("Median pay is INR 8.5 lakh.", facts) == ["8.5"]
    assert unsupported_numbers("The top 3 skills matter.", facts) == []  # small counts allowed


def test_brief_keeps_verified_findings_and_fills_numbers_from_stats():
    state = make_state(40)
    facts = facts_block(state["stats"], REQUEST, NOW.date(), 30)
    draft = BriefDraft(
        summary="Demand is broad. Pay grew 4,321% last year.",
        insights=[
            InsightDraft(statement="SQL appears in 100% of postings.", basis="skills"),
            InsightDraft(statement="Python demand doubled to 777 roles.", basis="skills"),
            InsightDraft(statement="Half of postings disclose pay.", basis="salary"),
            InsightDraft(
                statement="50% of postings disclose pay, at a median of INR 790,000.",
                basis="pay_disclosure",
            ),
        ],
        recommended_title="Data Analyst",
        lead_skills=["sql", "COBOL"],
        outlook="Competitive",
        outlook_reason="Seven employers compete for 40 analysts.",
    )

    brief = build_brief(draft, state, facts, NOW, extra_notes=[])

    assert [i.statement for i in brief.insights] == [
        "SQL appears in 100% of postings.",
        "Half of postings disclose pay.",
        "50% of postings disclose pay, at a median of INR 790,000.",
    ]
    skills, salary, mixed = brief.insights
    assert (skills.postings, skills.confidence) == (40, "High")
    assert (salary.postings, salary.confidence) == (20, "Medium")  # 20 postings disclose pay
    assert (mixed.postings, mixed.confidence) == (20, "Medium")  # rated on its pay figure
    assert brief.summary == "Demand is broad."  # sentence with a made-up figure removed
    assert brief.recommendations.lead_skills == ["SQL", "Python"]  # COBOL is in no posting
    band = brief.recommendations.salary_band
    assert band and band.currency == "INR" and band.low < band.median < band.high
    assert any("Dropped a finding" in n for n in brief.run_notes.notes)
    assert brief.run_notes.questions_and_answers[0].answer == "Yes"
    assert len(brief.sources) == 40


def test_no_postings_gives_an_honest_empty_brief():
    state = make_state(0)
    facts = facts_block(state["stats"], REQUEST, NOW.date(), 30)

    brief = build_brief(None, state, facts, NOW, extra_notes=["No relevant postings."])
    markdown = render_markdown(brief)

    assert brief.summary.startswith("No relevant job postings")
    assert brief.insights == [] and brief.recommendations.salary_band is None
    assert brief.outlook.rating == "Hard to fill"
    assert "not enough disclosed pay" in markdown
    assert "Only 0" not in markdown  # the empty case has its own note
    assert "near zero" in brief.outlook.reason
    assert "broadening the search to Bangalore" in brief.summary


def test_facts_state_how_concentrated_hiring_is():
    facts = facts_block(make_state(14)["stats"], REQUEST, NOW.date(), 30)
    # 7 employers (Co0..Co6) with 2 postings each: the top 3 hold 6 of 14.
    assert "7 distinct employers; the top 3 hold 6 postings (43%)" in facts
    assert "only covered the last 30 days" in facts and "last 30 days (" not in facts


def test_facts_say_where_a_broadened_search_looked():
    state = make_state(14)
    wide = PLAN.model_copy(update={"where": None, "title_variants": ["Data Analyst", "BI Analyst"]})
    assert "SEARCH SCOPE" not in facts_block(state["stats"], REQUEST, NOW.date(), 30)
    facts = facts_block(state["stats"], REQUEST, NOW.date(), 30, broadened_to=wide)
    assert "come from all of India, under the titles Data Analyst, BI Analyst." in facts


def test_facts_give_the_unstated_rest_of_each_breakdown():
    facts = facts_block(make_state(14)["stats"], REQUEST, NOW.date(), 30)
    assert "14 of them name any specific skill" in facts
    assert "SENIORITY (share of analysed): none stated; not stated: 14 (100%)." in facts


def test_markdown_has_every_section_for_a_normal_brief():
    state = make_state(12)
    facts = facts_block(state["stats"], REQUEST, NOW.date(), 30)
    markdown = render_markdown(build_brief(None, state, facts, NOW, extra_notes=[]))

    for heading in ("Hiring outlook", "## Summary", "## Key numbers", "## Insights",
                    "## Recommendations", "## Most requested skills", "## Run notes",
                    "## Sources", "Whole city? → Yes"):  # fmt: skip
        assert heading in markdown
