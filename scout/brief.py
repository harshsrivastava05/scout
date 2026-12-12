"""From MarketStats to the final brief.

The LLM never supplies numbers of its own. It sees a FACTS block rendered here from
MarketStats; every figure in its text is checked against that block; and posting
counts, confidence tags and the salary band are filled in from the stats.
"""

import re
from datetime import UTC, date, datetime

from scout.config import MIN_RELEVANT_POSTINGS
from scout.schemas import (
    MARKETS,
    Basis,
    BriefDraft,
    Count,
    HiringRequest,
    Insight,
    InsightDraft,
    MarketBrief,
    MarketStats,
    Outlook,
    Recommendations,
    RunNotes,
    SalaryBand,
    SearchPlan,
    SourcePosting,
)
from scout.state import ScoutState
from scout.stats import MEDIUM_MIN, canonical_skill, confidence, salary_spread_is_wide, skill_key

# --- Formatting (shared by FACTS and Markdown, so figures match exactly) ---------------


def money(value: float | None, currency: str) -> str:
    if value is None:
        return "n/a"
    rounded = round(value, -3) if value >= 10_000 else round(value)
    return f"{currency} {rounded:,.0f}"


def pct(part: float, whole: float = 1.0) -> str:
    return f"{part / whole * 100:.0f}%" if whole else "0%"


def tally(items: list[Count], limit: int = 8) -> str:
    shown = [f"{c.name}: {c.count} ({pct(c.share)})" for c in items[:limit]]
    return "; ".join(shown) or "none stated"


def unstated(mix: list[Count], stats: MarketStats) -> str:
    """The rest of a breakdown, so stated shares are never read as the whole picture."""
    rest = stats.analysed - sum(c.count for c in mix)
    return f"; not stated: {rest} ({pct(rest, stats.analysed)})" if rest else ""


def facts_block(
    stats: MarketStats,
    request: HiringRequest,
    today: date,
    window_days: int,
    *,
    broadened_to: SearchPlan | None = None,
) -> str:
    """Every figure the brief writer may quote, in the exact form it must quote it."""
    s, pay = stats, stats.salary
    lines = [
        f"ROLE: {request.role} | LOCATION: {request.location} | "
        f"MARKET: {MARKETS[s.market][0]} | AS OF: {today.isoformat()}",
        f"VOLUME: {s.relevant} relevant postings ({s.fetched} fetched; "
        f"{s.analysed} analysed for skills).",
    ]
    if broadened_to:  # the postings may not be from the place or titles the user asked for
        p = broadened_to
        lines.append(
            "SEARCH SCOPE: too few postings matched the request, so the search was broadened; "
            f"these postings come from {p.where or 'all of ' + MARKETS[p.country][0]}, "
            f"under the titles {', '.join(p.title_variants)}."
        )
    if s.median_age_days is not None:
        # Within the search window every posting is recent by construction; say so, so
        # "100% posted in the last 30 days" is never reported as a finding.
        recency = (
            f"RECENCY (the search only covered the last {window_days} days): median "
            f"posting age {s.median_age_days:g} days; {s.posted_last_7_days} posted in the "
            f"last 7 days ({pct(s.posted_last_7_days, s.relevant)})"
        )
        if window_days > 30:
            recency += (
                f"; {s.posted_last_30_days} in the last 30 days "
                f"({pct(s.posted_last_30_days, s.relevant)})"
            )
        lines.append(recency + ".")
    top3 = sum(c.count for c in s.top_employers[:3])  # tells "spread out" from "concentrated"
    lines.append(
        f"EMPLOYERS: {s.distinct_employers} distinct employers; the top 3 hold {top3} "
        f"postings ({pct(top3, s.relevant)}). Top: {tally(s.top_employers)}."
    )
    lines.append(f"TITLES: {tally(s.top_titles)}.")
    if pay.median is not None:
        lines.append(
            f"PAY (annual, {pay.currency}, employer-disclosed only): {pay.disclosed} of "
            f"{s.relevant} postings disclose pay ({pct(pay.disclosure_share)}). "
            f"Median {money(pay.median, pay.currency)}; middle 50% "
            f"{money(pay.p25, pay.currency)} to {money(pay.p75, pay.currency)}; range "
            f"{money(pay.minimum, pay.currency)} to {money(pay.maximum, pay.currency)}."
        )
    else:
        lines.append(f"PAY: none of the {s.relevant} relevant postings disclose pay.")
    if pay.converted_from:
        lines.append(
            f"PAY CONVERSION: from {pay.converted_from} at 1 {pay.converted_from} = "
            f"{pay.fx_rate:g} {pay.currency} (ECB rate, {pay.fx_date})."
        )
    if pay.predicted_excluded:
        lines.append(
            f"PAY ESTIMATES EXCLUDED: {pay.predicted_excluded} postings had only an "
            "Adzuna salary estimate."
        )
    lines += [
        f"SKILLS (shares are of all {s.analysed} analysed postings; only {s.skills_named} of "
        f"them name any specific skill): {tally(s.skills, 15)}.",
        f"SENIORITY (share of analysed): {tally(s.seniority_mix)}{unstated(s.seniority_mix, s)}.",
        f"WORK MODE (share of analysed): {tally(s.work_mode_mix)}{unstated(s.work_mode_mix, s)}.",
        f"CONTRACT (share of relevant): {tally(s.contract_mix)}.",
    ]
    return "\n".join(lines)


# --- Figure checking -------------------------------------------------------------------

NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
# ponytail: small integers ("top 3", "2x") are allowed unchecked; they could hide a
# made-up small count. Tighten to exact matching if that shows up in reviews.
SMALL_NUMBER = 10


def _value(token: str) -> float:
    return float(token.replace(",", ""))


def unsupported_numbers(text: str, facts: str) -> list[str]:
    """Figures in `text` that do not appear in FACTS."""
    allowed = {_value(t) for t in NUMBER.findall(facts)}
    return [
        t
        for t in NUMBER.findall(text)
        if _value(t) not in allowed and not (_value(t).is_integer() and _value(t) <= SMALL_NUMBER)
    ]


def unverified_figures(draft: BriefDraft, facts: str) -> list[str]:
    texts = [draft.summary, draft.outlook_reason, *(i.statement for i in draft.insights)]
    return sorted({n for text in texts for n in unsupported_numbers(text, facts)})


# --- Assembly --------------------------------------------------------------------------


def evidence(stats: MarketStats, basis: Basis) -> tuple[int, bool]:
    """How many postings a finding rests on, and whether that evidence is mixed."""
    if basis == "salary":
        return stats.salary.disclosed, salary_spread_is_wide(stats.salary)
    if basis == "skills":  # a share is only as good as the postings that name skills
        return stats.skills_named, False
    if basis in ("seniority", "work_mode"):
        return stats.analysed, False
    return stats.relevant, False


def quotes_pay(statement: str, stats: MarketStats) -> bool:
    return bool(re.search(rf"\b{stats.salary.currency} \d", statement))


def build_brief(
    draft: BriefDraft | None,
    state: ScoutState,
    facts: str,
    now: datetime,
    extra_notes: list[str],
) -> MarketBrief:
    stats, request, plan = state["stats"], state["request"], state["plan"]
    notes = [
        *state.get("notes", []),
        *extra_notes,
        *standard_notes(stats, state.get("broadens", 0)),
    ]
    draft = draft or fallback_draft(stats, request, plan)

    insights = []
    for item in draft.insights:
        if bad := unsupported_numbers(item.statement, facts):
            notes.append(f"Dropped a finding with figures not in the data ({', '.join(bad)}).")
            continue
        postings, mixed = evidence(stats, item.basis)
        if item.basis != "salary" and quotes_pay(item.statement, stats):
            # A finding is only as strong as its weakest figure: pay rests on fewer postings.
            postings, mixed = evidence(stats, "salary")
        insights.append(
            Insight(
                statement=item.statement,
                basis=item.basis,
                postings=postings,
                confidence=confidence(postings, mixed=mixed),
            )
        )

    summary = verified_sentences(draft.summary, facts)
    if summary != draft.summary.strip():
        notes.append("Removed summary text with figures not in the data.")
    reason = draft.outlook_reason
    if unsupported_numbers(reason, facts):
        reason = fallback_reason(stats)

    return MarketBrief(
        role=request.role,
        location=request.location,
        market=stats.market,
        generated_at=now,
        summary=summary or fallback_summary(stats, request, plan),
        outlook=Outlook(rating=draft.outlook, reason=reason),
        insights=insights,
        recommendations=Recommendations(
            job_title=draft.recommended_title.strip() or plan.title_variants[0],
            salary_band=salary_band(stats),
            lead_skills=lead_skills(draft.lead_skills, stats),
        ),
        stats=stats,
        run_notes=run_notes(state, stats, notes),
        sources=sources(state),
    )


def verified_sentences(text: str, facts: str) -> str:
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    return " ".join(s for s in sentences if s and not unsupported_numbers(s, facts))


def salary_band(stats: MarketStats) -> SalaryBand | None:
    pay = stats.salary
    if pay.median is None or pay.p25 is None or pay.p75 is None:
        return None
    return SalaryBand(
        currency=pay.currency,
        low=pay.p25,
        median=pay.median,
        high=pay.p75,
        postings=pay.disclosed,
        confidence=confidence(pay.disclosed, mixed=salary_spread_is_wide(pay)),
    )


def lead_skills(proposed: list[str], stats: MarketStats) -> list[str]:
    """Keep only skills that postings actually ask for; top up from the most requested."""
    known = {skill_key(c.name): c.name for c in stats.skills}  # most requested first
    chosen: list[str] = []
    for name in proposed:
        skill = known.get(skill_key(canonical_skill(name)))
        if skill and skill not in chosen:
            chosen.append(skill)
    for skill in known.values():
        if len(chosen) >= 3:
            break
        if skill not in chosen:
            chosen.append(skill)
    return chosen[:6]


def standard_notes(stats: MarketStats, broadens: int) -> list[str]:
    pay, notes = stats.salary, []
    if 0 < stats.relevant < MIN_RELEVANT_POSTINGS:  # 0 gets its own note
        after = f" after {broadens} broadened searches" if broadens else ""
        notes.append(
            f"Only {stats.relevant} relevant postings{after}; treat findings as directional."
        )
    if pay.converted_hourly or pay.converted_monthly:
        notes.append(
            f"{pay.converted_hourly} disclosed salaries read as hourly and "
            f"{pay.converted_monthly} as monthly were annualised (2,080 hours; 12 months)."
        )
    if pay.predicted_excluded:
        notes.append(
            f"{pay.predicted_excluded} postings had only an Adzuna salary estimate and were "
            "left out of pay figures."
        )
    if pay.converted_from:
        notes.append(
            f"Pay converted from {pay.converted_from} to {pay.currency} at {pay.fx_rate:g} "
            f"(ECB reference rate, {pay.fx_date})."
        )
    notes.append(
        "Skills are read from short posting snippets (about 500 characters); "
        f"{stats.skills_named} of {stats.analysed} analysed postings name a specific skill, "
        "so skill shares are lower bounds."
    )
    notes.append(
        "Job postings measure employer demand only; without candidate-supply data the "
        "hiring outlook is a demand-side estimate."
    )
    return notes


def run_notes(state: ScoutState, stats: MarketStats, notes: list[str]) -> RunNotes:
    searches = [
        f"{c.query}: {c.returned} returned, {c.new} new" + (f" ({c.error})" if c.error else "")
        for c in state.get("search_log", [])
    ]
    return RunNotes(
        questions_and_answers=state.get("clarifications", []),
        assumptions=state.get("assumptions", []),
        searches=searches,
        broadened_searches=state.get("broadens", 0),
        postings_fetched=stats.fetched,
        postings_relevant=stats.relevant,
        postings_analysed=stats.analysed,
        notes=notes,
    )


def sources(state: ScoutState) -> list[SourcePosting]:
    postings = state.get("postings", {})
    relevant = [postings[i] for i in state.get("relevant_ids", [])]
    relevant.sort(key=lambda p: p.created.timestamp() if p.created else 0, reverse=True)
    return [
        SourcePosting(
            id=p.id,
            title=p.title,
            company=p.company,
            location=p.location,
            posted=p.created.date().isoformat() if p.created else None,
            url=p.url,
        )
        for p in relevant
    ]


# --- Fallbacks: no data, or the brief writer failed --------------------------------------


def fallback_summary(stats: MarketStats, request: HiringRequest, plan: SearchPlan) -> str:
    where = f"{request.role} in {request.location}"
    if not stats.relevant:
        widest = plan.where or f"all of {MARKETS[plan.country][0]}"
        return (
            f"No relevant job postings for {where} were found on Adzuna, even after "
            f"broadening the search to {widest}, so this brief has no market figures."
        )
    return (
        f"Found {stats.relevant} relevant postings for {where} "
        f"from {stats.distinct_employers} employers."
    )


def fallback_reason(stats: MarketStats) -> str:
    if not stats.relevant:
        return (
            "No relevant postings were found even after broadening, so visible demand is "
            "near zero and any hire will need sourcing beyond job boards."
        )
    return f"Based on {stats.relevant} relevant postings from {stats.distinct_employers} employers."


def fallback_draft(stats: MarketStats, request: HiringRequest, plan: SearchPlan) -> BriefDraft:
    """A plain, figures-only draft built from the stats."""
    pay, insights = stats.salary, []
    if stats.relevant:
        insights.append(
            InsightDraft(
                statement=f"{stats.relevant} relevant postings from "
                f"{stats.distinct_employers} distinct employers.",
                basis="volume",
            )
        )
    if pay.median is not None:
        insights.append(
            InsightDraft(
                statement=f"Median disclosed pay is {money(pay.median, pay.currency)} a year.",
                basis="salary",
            )
        )
    if stats.skills:
        top = ", ".join(f"{c.name} ({pct(c.share)})" for c in stats.skills[:5])
        insights.append(InsightDraft(statement=f"Most requested skills: {top}.", basis="skills"))
    # ponytail: crude volume rule, used only when there is no LLM-written outlook.
    if stats.relevant < MEDIUM_MIN:
        rating = "Hard to fill"
    elif stats.distinct_employers >= 20:
        rating = "Competitive"
    else:
        rating = "Favourable"
    return BriefDraft(
        summary=fallback_summary(stats, request, plan),
        insights=insights,
        recommended_title=plan.title_variants[0],
        lead_skills=[c.name for c in stats.skills[:5]],
        outlook=rating,
        outlook_reason=fallback_reason(stats),
    )


# --- Markdown --------------------------------------------------------------------------

SOURCES_SHOWN = 20


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render_markdown(brief: MarketBrief) -> str:
    s, pay, rec, notes = brief.stats, brief.stats.salary, brief.recommendations, brief.run_notes
    out = [
        f"# Talent market brief: {brief.role}, {brief.location}",
        "",
        f"*{MARKETS[brief.market][0]} · {s.relevant} relevant postings · "
        f"generated {brief.generated_at.astimezone(UTC):%Y-%m-%d}*",
        "",
        f"**Hiring outlook: {brief.outlook.rating}.** {brief.outlook.reason}",
        "",
        "## Summary",
        "",
        brief.summary,
        "",
        "## Key numbers",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Relevant postings | {s.relevant} (of {s.fetched} fetched) |",
        f"| Distinct employers | {s.distinct_employers} |",
    ]
    if s.median_age_days is not None:
        recent = f"{s.posted_last_7_days} ({pct(s.posted_last_7_days, s.relevant)})"
        out.append(f"| Posted in the last 7 days | {recent} |")
    if pay.median is not None:
        middle = f"{money(pay.p25, pay.currency)} to {money(pay.p75, pay.currency)}"
        out.append(
            f"| Median annual pay | {money(pay.median, pay.currency)} (middle 50%: {middle}) |"
        )
    out.append(f"| Postings disclosing pay | {pay.disclosed} ({pct(pay.disclosure_share)}) |")

    if brief.insights:
        out += ["", "## Insights", "", "| Finding | Confidence | Postings |", "|---|---|---|"]
        out += [f"| {_cell(i.statement)} | {i.confidence} | {i.postings} |" for i in brief.insights]

    band = rec.salary_band
    band_text = (
        f"{money(band.low, band.currency)} to {money(band.high, band.currency)} a year, "
        f"median {money(band.median, band.currency)} "
        f"({band.confidence} confidence, {band.postings} postings)"
        if band
        else "not enough disclosed pay to recommend one"
    )
    out += [
        "",
        "## Recommendations",
        "",
        f"- **Job title:** {rec.job_title}",
        f"- **Salary band:** {band_text}",
        f"- **Lead the job description with:** {', '.join(rec.lead_skills) or 'no skills found'}",
    ]

    if s.skills:
        out += ["", "## Most requested skills", ""]
        out += [
            f"Share of {s.analysed} analysed postings; {s.skills_named} name a specific skill.",
            "",
        ]
        out += ["| Skill | Postings | Share |", "|---|---|---|"]
        out += [f"| {_cell(c.name)} | {c.count} | {pct(c.share)} |" for c in s.skills]
    if s.top_employers:
        out += ["", "## Top hiring employers", "", "| Employer | Postings |", "|---|---|"]
        out += [f"| {_cell(c.name)} | {c.count} |" for c in s.top_employers]

    out += ["", "## Run notes", "", "**Questions asked**", ""]
    out += [f"- {qa.question} → {qa.answer}" for qa in notes.questions_and_answers] or [
        "- None; the request was clear."
    ]
    if notes.assumptions:
        out += ["", "**Assumptions**", "", *(f"- {a}" for a in notes.assumptions)]
    out += [
        "",
        "**Data**",
        "",
        f"- {notes.postings_fetched} postings fetched, {notes.postings_relevant} relevant, "
        f"{notes.postings_analysed} analysed for skills; "
        f"{notes.broadened_searches} broadened searches.",
        *(f"- Search: {q}" for q in notes.searches),
        *(f"- {n}" for n in notes.notes),
    ]

    if brief.sources:
        out += [
            "",
            "## Sources",
            "",
            f"Newest {min(SOURCES_SHOWN, len(brief.sources))} of the {len(brief.sources)} "
            "relevant postings (all are listed in the JSON brief):",
            "",
        ]
        for p in brief.sources[:SOURCES_SHOWN]:
            title = f"[{p.title}]({p.url})" if p.url else p.title
            details = " · ".join(x for x in (p.company, p.location, p.posted) if x)
            out.append(f"- {title} · {details}")
    return "\n".join(out) + "\n"
