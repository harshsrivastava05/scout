"""Every prompt the agent sends, in one place.

Each function returns the message list for one node. User-supplied text is
wrapped in tags so the model can tell data from instructions.
"""

from collections.abc import Sequence

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from scout.schemas import MARKETS, QA, HiringRequest, Posting, SearchCall, SearchPlan

SUPPORTED_MARKETS = ", ".join(f"{name} ({code})" for code, (name, _) in MARKETS.items())


def _request_block(request: HiringRequest) -> str:
    fields = request.model_dump(exclude_none=True)
    return "<request>\n" + "\n".join(f"{k}: {v}" for k, v in fields.items()) + "\n</request>"


def _qa_block(clarifications: Sequence[QA]) -> str:
    if not clarifications:
        return "<clarifications>none yet</clarifications>"
    pairs = "\n".join(f"Q: {qa.question}\nA: {qa.answer}" for qa in clarifications)
    return f"<clarifications>\n{pairs}\n</clarifications>"


def _searches_block(searches: Sequence[SearchCall]) -> str:
    if not searches:
        return "<searches>none yet</searches>"
    lines = "\n".join(
        f"- {s.query}: {s.returned} returned, {s.new} new" + (f", {s.error}" if s.error else "")
        for s in searches
    )
    return f"<searches>\n{lines}\n</searches>"


INTAKE_SYSTEM = f"""\
You are the intake step of a talent-market research agent. Recruitment account \
managers give you a hiring request; later steps search live job postings for it and \
summarise the market (demand, pay, skills).

Your job: restate the request precisely, and decide whether anything is ambiguous \
enough that searching now would research the wrong market.

Ask a clarifying question only when a reasonable reader could take the request in \
materially different ways that change WHICH postings to search for or WHERE:
- Ambiguous role family: "Engineer" (software, civil, mechanical, electrical...), \
"Analyst" (data, business, financial...), "Consultant", "Designer", "Associate", or \
"Manager" without a function.
- Ambiguous location scope: a state, province or country where the user may mean one \
city ("Texas": the whole state or one metro area?), or a place name shared by several \
countries ("Cambridge", "Perth").
- A location outside the supported markets: offer the closest supported markets. \
Every option must be a supported market; never offer to keep the unsupported place, \
because it cannot be searched.

Do not ask about seniority, remote/on-site, salary or currency: record an assumption \
instead. Never ask again about something already answered. If an answer was vague \
("any", "not sure"), you may ask once more with more concrete options.

Questions: at most 3, each answerable in a few words, each with 2-4 short options \
(most likely first).

Normalising the request:
- role: the standard job title employers use in ads, e.g. "Data Analyst". Keep the \
user's meaning; never narrow it on your own ("Engineer" stays "Engineer" until the user \
says which kind).
- location: place plus country, e.g. "Bangalore, India" or "Texas, United States".
- seniority, work_mode, currency: only from what the user said.
- assumptions: every interpretation you made that the user did not state.

Supported markets: {SUPPORTED_MARKETS}."""

FINAL_ROUND = """\
This is the final round: you may not ask more questions. Return no questions, resolve \
anything still ambiguous with the most common interpretation, and record each one under \
assumptions."""


def intake(request: HiringRequest, clarifications: Sequence[QA], *, final_round: bool):
    parts = [_request_block(request), _qa_block(clarifications)]
    if final_round:
        parts.append(FINAL_ROUND)
    return [SystemMessage(INTAKE_SYSTEM), HumanMessage("\n\n".join(parts))]


PLAN_SYSTEM = f"""\
You plan job searches on the Adzuna jobs API for a talent-market brief.

- country: the Adzuna market code for the location.
- where: the location as Adzuna understands it, a city ("Bangalore", "Austin") or a \
region ("Texas", "Ontario"), without the country name. Use "" to search the whole country.
- title_variants: 1-4 titles employers actually use in ads for this same job, most \
common first, starting with the request's role. Only true synonyms (e.g. "Software \
Engineer" -> "Software Developer"); no seniority words, no locations, no other occupations.
- max_days_old: 30 normally; 60 for niche roles or small markets.
- target_postings: about 150 for common roles in large markets; 60-100 for niche roles \
or small places.

Follow the user's answers and the recorded assumptions.
Supported markets: {SUPPORTED_MARKETS}."""


def plan(request: HiringRequest, clarifications: Sequence[QA], assumptions: Sequence[str]):
    assumed = "\n".join(f"- {a}" for a in assumptions) or "none"
    body = f"{_request_block(request)}\n\n{_qa_block(clarifications)}\n\n"
    body += f"<assumptions>\n{assumed}\n</assumptions>"
    return [SystemMessage(PLAN_SYSTEM), HumanMessage(body)]


FETCH_SYSTEM = """\
You collect job postings for a market analysis by calling the search_jobs tool.

Use the plan's country, where and max_days_old exactly, and its title variants as `what`.
1. First turn: call search_jobs for page 1 of every title variant, all at once.
2. Next turns: while unique postings are below the target, request the next page of \
queries whose last page was full (50 postings), the most productive first.
3. Stop by replying with one short sentence and no tool calls when the target is \
reached, results run out, or new pages are mostly duplicates.
Searches already made are cached and return nothing new: do not repeat them. If a call \
returns an error, retry it at most once."""


def fetch(plan: SearchPlan, unique_so_far: int, searches: Sequence[SearchCall]):
    body = (
        f"<plan>\n{plan.model_dump_json(indent=2)}\n</plan>\n\n"
        f"Unique postings collected so far: {unique_so_far} (target {plan.target_postings}).\n\n"
        f"{_searches_block(searches)}"
    )
    return [SystemMessage(FETCH_SYSTEM), HumanMessage(body)]


SCREEN_SYSTEM = """\
You screen job postings for a market analysis of one role.

A posting is relevant when the person hired would do this role's job, even if the \
title wording, seniority or specialisation differs. It is not relevant when it is a \
different occupation that merely shares a keyword. For example, for "Data Analyst": \
"Junior Data Analyst" and "BI Analyst" are relevant; "Data Entry Operator" and \
"Data Engineer" are not. Ignore seniority.

Return the line numbers of the relevant postings."""


def screen(request: HiringRequest, postings: Sequence[Posting]):
    lines = "\n".join(
        f"{i}. {p.title} | {p.company or 'unknown employer'}" for i, p in enumerate(postings)
    )
    body = f"Role: {request.role} ({request.location})\n\n<postings>\n{lines}\n</postings>"
    return [SystemMessage(SCREEN_SYSTEM), HumanMessage(body)]


EXTRACT_SYSTEM = """\
You read job postings for a market analysis of one role. For every numbered posting, \
return its line number and:
- skills: specific tools, technologies, techniques, certifications and domain \
knowledge the posting asks of the candidate, most important first, at most 12. Use \
canonical names ("PostgreSQL" not "postgres", "Excel" not "MS Excel"). Do not list the \
role's own function or a restatement of the title ("Data Analysis" for a Data Analyst, \
"Software Development" for a Software Engineer), the employer's industry, or generic \
soft skills. The employer's own products, services or mission ("we build AI \
solutions") are not skills. Only list skills the text asks of the candidate; never infer \
them from the title alone. Return [] if none are mentioned.
- seniority: only when the title or text makes it clear. intern; junior (0-2 years); \
mid (2-5 years); senior (5+ years or "Senior"); lead (lead, staff, principal, or \
managing a team); executive (director and above).
- work_mode: remote, hybrid or onsite, only when stated.
Return one entry for every line."""


def extract(role: str, postings: Sequence[Posting]):
    lines = "\n".join(
        f"{i}. {p.title} | {p.company or 'unknown employer'} | {p.location or ''}\n"
        f"   {p.description or '(no description)'}"
        for i, p in enumerate(postings)
    )
    body = f"Role: {role}\n\n<postings>\n{lines}\n</postings>"
    return [SystemMessage(EXTRACT_SYSTEM), HumanMessage(body)]


BROADEN_SYSTEM = """\
A job search found too few relevant postings for a reliable market analysis. Return a \
broader search plan, changing what most likely limits the results:
1. Location: one level wider (city -> metro area or state/region; region -> whole \
country with where = "").
2. Titles: add up to 2 adjacent titles employers use for essentially the same work.
3. Recency: raise max_days_old (at most 90).
Keep the same country and occupation. On the second attempt, widen more aggressively."""


def broaden(
    request: HiringRequest,
    current: SearchPlan,
    relevant: int,
    needed: int,
    searches: Sequence[SearchCall],
    attempt: int,
) -> list[BaseMessage]:
    body = (
        f"{_request_block(request)}\n\n<plan>\n{current.model_dump_json(indent=2)}\n</plan>\n\n"
        f"Relevant postings found: {relevant} (need {needed}). Broadening attempt {attempt}.\n\n"
        f"{_searches_block(searches)}"
    )
    return [SystemMessage(BROADEN_SYSTEM), HumanMessage(body)]


BRIEF_SYSTEM = """\
You write a talent-market brief that a recruitment account manager will hand to a \
client. Your only source is the FACTS block, computed from live job postings.

Figures: quote every number exactly as written in FACTS (same rounding and currency \
format, e.g. "INR 850,000" or "43%"). Never compute, convert or estimate new numbers. \
If FACTS lack something (for example no disclosed pay), say so plainly. If FACTS have a \
SEARCH SCOPE line, the summary must say where and under which titles the postings were \
found; never present them as postings from the requested location.

Write:
- summary: 2-3 sentences on demand, pay and the skills employers want, for this role \
and location.
- insights: 4-7 specific findings a client can act on, most useful first. Each states \
one finding and names its basis: volume, recency, employers, salary, pay_disclosure, \
skills, seniority, work_mode or contract. Prefer concrete comparisons ("SQL appears in \
69% of postings, Python in 50%") over generic statements. When a breakdown has a large \
"not stated" share, or few postings name any skill, say so instead of implying the \
stated shares are the whole picture.
- recommended_title: the title to advertise, taken from the common TITLES (add a \
seniority word only if the request specifies one).
- lead_skills: 3-6 skills from SKILLS to lead the job description with.
- outlook, exactly one of (postings show demand, not talent supply, so judge from these \
demand signals):
  Favourable (plenty of talent relative to demand): modest volume from a handful of \
employers, generalist skills; standard pay competes.
  Competitive (many employers chasing the same profile): many postings spread across \
many different employers, much of it recent; pay and ad quality matter.
  Hard to fill (scarce talent or high demand): a specialised or senior skill mix, \
long-open postings, premium pay, or very high demand such as employers hiring in bulk \
(one employer with dozens of openings); expect a long time-to-hire or premium pay.
- outlook_reason: one line citing the FACTS figures behind the outlook. When evidence \
is thin (few postings), say so."""


def write_brief(facts: str) -> list[BaseMessage]:
    return [SystemMessage(BRIEF_SYSTEM), HumanMessage(f"<facts>\n{facts}\n</facts>")]


def fix_figures(draft_json: str, figures: Sequence[str]) -> list[BaseMessage]:
    return [
        HumanMessage(
            f"Your draft used figures that are not in FACTS: {', '.join(figures)}. Return the "
            "draft again, using only figures exactly as written in FACTS.\n\n"
            f"<previous_draft>\n{draft_json}\n</previous_draft>"
        )
    ]
