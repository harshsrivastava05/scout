# Talent Market Scout Agent: Build Plan

Goal: build a LangGraph agent that turns a hiring request ("Engineer, Texas") into a market brief backed by real job postings. It pauses to ask the user questions when it needs them, and the UI is small but animated. There are 3 days. A working core comes first and the extras come second; if time runs short, use the cut line in §9.

## Status (end of 2026-12-12)

| Phase | State |
|---|---|
| 1. Foundation and data access | Done |
| 2. Graph core and both pauses | Done |
| 3. Analysis engine | Done |
| 4. Brief, memory and hardening | Done: edge cases run live, figures hand-checked against raw postings, offline replay mode, fallback tests |
| 5. API and UI | Done and tested in real Chrome (desktop, mobile, reduced motion, refresh mid-pause, lost run). shadcn was dropped: a handful of hand-written primitives in `web/src/components/ui.tsx` plus the vendored starc007 loader cover it with less code |
| 6. Ship | Dockerfile, render.yaml, CI, README and WRITEUP written. Left: push to the user's repo, deploy on Render (needs the paid Adzuna plan), record the demo |

Adzuna quota: the 25 test calls are used up (it still answered at 26); upgrade before deploying or the interview. Tests: run in Docker (see the README).

---

## 0. Decisions so far

| Area | Choice | Why |
|---|---|---|
| Language | Python 3.12, managed with `uv` | The spec prefers Python, and uv gives fast installs with a lock file. |
| Agent | LangGraph `StateGraph` plus LangChain | Required by the spec. |
| LLM | DeepSeek through `init_chat_model`: `deepseek:deepseek-v4-pro` for reasoning nodes, `deepseek:deepseek-flash` for bulk extraction and screening | About 3–6 cents per run. Model names live in `.env`, so switching to Claude, GPT or Gemini means editing that file, not the code. |
| Jobs data | Adzuna API | Recommended by the spec. Covers 19 countries and includes salary fields. New apps get only 25 test calls; the API Access plan (5,000 a month, 500 a day) is needed before deploying and for the interview. Local runs save responses in `.cache/adzuna`, so reruns cost less. |
| API | FastAPI, streaming graph events to the UI over SSE (server-sent events) | Streaming lets the UI animate each step as it happens. |
| UI | Vite + React + TypeScript + Tailwind + shadcn/ui + `motion`, plus a few 21st.dev components | 21st.dev components install through the shadcn CLI, so they fit this stack. |
| Visual design | Minimal premium SaaS: off-cream background, red accent, yellow outlines; Instrument Serif and Caveat, plus Inter for UI text; loader from 21st.dev (starc007) | Decided 2026-12-12. Details in §6. |
| Persistence | `MemorySaver` checkpointer and `InMemoryStore` | MemorySaver is what the spec accepts. Moving to SQLite or Postgres later is a one-line change. |
| Deploy | Render free web service, built from one Dockerfile | It deploys automatically on every push to GitHub. One URL serves both the UI and the API. |
| Repo root | this folder (`joveo/`) | `.gitignore` excludes `*.pdf`, so the assessment PDF never gets committed. |
| GitHub | The user creates the public repo and shares the link; it is then added as `origin` and every local commit is pushed | Decided 2026-12-12. Until then, commits stay local. |

---

## 1. The graph

```mermaid
flowchart TD
    S([START]) --> intake
    intake -->|"open questions AND rounds < 2"| clarify
    intake -->|"clear, or 2 rounds used"| plan_search
    clarify -. "interrupt() → Command(resume=answers)" .-> intake
    plan_search -->|review_plan = true| review_plan
    plan_search -->|review_plan = false| fetch
    review_plan -. "interrupt() → approve / edit" .-> fetch
    fetch --> screen
    screen -->|"too few AND broadens < 2"| broaden
    broaden --> fetch
    screen -->|"enough, or retries used: Send × N"| analyse_batch
    screen -->|"0 relevant"| compute_stats
    analyse_batch --> compute_stats
    compute_stats --> write_brief --> E([END])
```

| Node | What it does | LLM? |
|---|---|---|
| `intake` | Turns the request into a typed `HiringRequest`, loads saved preferences from the Store, and decides whether 0–3 clarifying questions are needed. Each question comes with 2–4 suggested answers. | pro |
| `clarify` | **Pause #1.** Calls `interrupt({"kind": "clarify", ...})`. On resume it saves the questions and answers, then goes back to `intake` to re-check the request. | none |
| `plan_search` | Writes a `SearchPlan`: Adzuna country (which also fixes the currency), location text, 1–4 job-title variants, how many days back to search, and a target posting count. | pro |
| `review_plan` | **Pause #2** (optional). The user approves or edits the plan, and the edits are validated against `SearchPlan`. | none |
| `fetch` | Calls the model with the `search_jobs` tool bound to it. The model chooses the queries and pages, for up to 3 turns and 8 calls. Results are deduplicated into state. | flash |
| `screen` | Reads only titles and company names and marks which postings actually match the role. The "enough postings?" decision runs on this count. | flash |
| `broaden` | Widens the plan: location one level up, more title synonyms, a longer date range. Records why in the run notes. | pro |
| `analyse_batch` | Runs in parallel through `Send`, one call per batch of 40 postings. Extracts skills, seniority and work mode for each posting. | flash |
| `compute_stats` | Plain Python with no LLM: counts, recency, employers, salary quartiles, skill frequencies and confidence levels. | none |
| `write_brief` | The LLM writes the wording. Python fills in every number, then checks that each number in the text exists in the computed stats. | pro |

The two required decisions are conditional edges, and each router is a pure function that can be tested on its own:
- `route_after_intake(state)` sends the run to `clarify` when there are open questions and `clarify_rounds < 2`. Otherwise it sends it to `plan_search`. A vague answer to a question gets one more round; after that the agent goes ahead and records its assumptions.
- `route_after_screen(state)` returns a list of `Send("analyse_batch", ...)` when `len(relevant) >= MIN_POSTINGS` (30) or both broadens are used up. Otherwise it returns `"broaden"`. With zero relevant postings it goes to `compute_stats`, and the brief then says there isn't enough data.

### State (`scout/state.py`): you need to be able to explain each field

| Field | Type | Purpose |
|---|---|---|
| `request` | `HiringRequest` | What to research. Intake rewrites it as answers arrive |
| `review_plan` | `bool` | Whether to pause for plan approval before fetching |
| `open_questions` | `list[ClarifyingQuestion]` | Questions intake wants answered; an empty list means the request is clear |
| `clarifications` | `list[QA]`, appended | Every question asked and the answer given, used in run notes |
| `clarify_rounds` | `int` | How many times the run has paused for questions; at most 2 |
| `assumptions` | `list[str]` | Interpretations intake made without the user stating them |
| `plan` | `SearchPlan` | The current search plan; broaden replaces it |
| `search_log` | `list[SearchCall]`, appended | Every `search_jobs` call made, used by broaden and the run notes |
| `postings` | `dict[str, Posting]`, merged | Postings keyed by Adzuna id, with duplicates removed by fingerprint |
| `relevant_ids` | `list[str]` | Postings that are the requested role; the "enough postings?" decision uses this |
| `broadens` | `int` | How many times the search has been broadened; at most 2 |
| `notes` | `list[str]`, appended | Warnings and decisions for the brief's run notes |
| `extractions` | `list[PostingExtraction]`, appended | *(Phase 3)* Results collected from the parallel batches |
| `stats` | `MarketStats` | *(Phase 3)* Every number in the brief comes from here |
| `brief`, `brief_markdown` | `MarketBrief`, `str` | *(Phase 4)* The final output |

Fields marked "appended" or "merged" have reducers (`operator.add`, `merge_postings`), so repeated fetches and parallel `Send` branches add to them instead of overwriting each other.

---

## 2. Design decisions to explain in the interview

1. **The LLM writes words and Python computes numbers.** Counts, medians, quartiles and percentages all come from `stats.py`. The brief model only receives pre-formatted figures, and a validator rejects any number in the text that isn't in the stats, retrying once. This is how "every number traces back to real postings" is met.
2. **Postings stay out of the model's context.** `search_jobs` uses `@tool(response_format="content_and_artifact")`. The model sees a one-line summary ("50 postings, 41 new, 112 total"), and the raw postings go into state through `ToolMessage.artifact`.
3. **The model decides how to use the tool, and the graph decides when to stop.** Inside `fetch` the model picks queries and pages. The "enough postings?" and "broaden?" decisions are graph edges with fixed limits, so the run can't loop forever.
4. **Nodes that pause have no side effects before `interrupt()`.** On resume LangGraph runs the node again from the top, so `clarify` and `review_plan` do nothing before they pause.
5. **Every run gets its own `thread_id`, and the checkpointer saves state after each step.** That is why resuming works: `Command(resume=...)` on the same thread continues from the pause, even after a browser refresh, because `GET /api/runs/{id}` reloads the saved state.
6. **Everything has a limit.** At most 2 clarify rounds, 2 broadens, 8 tool calls per fetch, 3 model turns per fetch, and batches of 40.
7. **The analysis always runs in batches.** Using 40 postings per batch even for small runs means there is one code path. More than 200 postings simply means more batches running in parallel.
8. **Adzuna's own aggregate endpoints are not used** (`/histogram`, `/top_companies`, `/history`). The spec forbids basing the solution on an existing salary product, so all aggregation happens in our own code.

---

## 3. Data handling details

**Adzuna** (`scout/adzuna.py`)
- Endpoint: `GET /v1/api/jobs/{country}/search/{page}`, with `results_per_page=50` and the parameters `what`, `where` and `max_days_old`.
- A 10s timeout. On 429, 5xx or a timeout it retries 3 times with backoff (1s, 2s, 4s). After that the tool returns `"error: ..."` as its content and an empty list of postings. It never raises, so the model and the run notes both see the failure.
- An in-memory cache keyed by query parameters saves quota when you rerun a search. Free-key limits are reportedly about 25 calls per minute and 250 per day; this comes from third-party sites, so **confirm on the developer portal on Day 1**.
- Dedupe key: `fingerprint = norm(title) | norm(company) | norm(location)`. This catches the same job posted through several boards with different IDs.

**Salary** (`scout/stats.py`)
- Postings with `salary_is_predicted == "1"` are excluded. Adzuna estimates those, so they are not disclosed pay.
- Disclosure share = postings with real salary data ÷ relevant postings.
- Each posting's value is the midpoint of min and max, or whichever one exists.
- The pay period is guessed from the size of the number, with limits per currency: below the hourly limit it is multiplied by 2080, below the monthly limit by 12, and anything else is treated as annual. Implausible values are dropped and counted in the run notes. Mark this with `# ponytail: magnitude heuristic`.
- The brief reports the median, p25 and p75 (`statistics.quantiles`), always as annual figures, in the market's currency. If the user prefers another currency (saved in the Store), it is converted with the Frankfurter (ECB) exchange rate, and the rate and date go in the run notes.

**Skills**
- The flash model returns canonical skill names for each posting. Python then normalises them (lowercase, strip punctuation, a short alias list: postgres→PostgreSQL, k8s→Kubernetes, ms excel→Excel, …).
- Each skill is counted once per posting by turning each posting's skills into a set. Shares are calculated against relevant postings.

**Confidence thresholds**: `n` is the number of postings behind the insight; for salary it is the number that disclose pay.

| Tag | Rule | Reason |
|---|---|---|
| High | n ≥ 30 | One posting changes a share by at most about 3 points, and quartiles hold steady. |
| Medium | 10 ≤ n < 30 | One posting changes a share by 3–10 points, so share with a caveat. |
| Low | n < 10 | One posting changes a share by more than 10 points, so the insight is directional only. |

A salary insight drops one level when the evidence is mixed, meaning the middle-50% spread (p75 − p25) is wider than the median.

**Hiring outlook.** The model applies a rubric to signals from `compute_stats`: how many postings, how many different employers, share posted in the last 7 days, required seniority, and pay spread. **The brief will say this openly:** job postings only show demand, and nothing in this data measures how much talent is available. The outlook is therefore an estimate from demand, and that belongs in the write-up's failure modes.

---

## 4. Output schemas (`scout/schemas.py`)

- `HiringRequest`: role, location, seniority?, work_mode?, currency?, review_plan
- `ClarifyingQuestion`: question, options[2–4]. `IntakeResult`: request, questions[≤3], assumptions
- `SearchPlan`: country (a fixed list of Adzuna countries), where, title_variants[1–4], max_days_old, target_postings
- `Posting`: id, title, company, location, created, salary_min/max, salary_is_predicted, contract_time, url, snippet
- `PostingExtraction`: posting_id, skills[], seniority, work_mode
- `MarketStats`: volume, recency, employers, salary block, skills, work-mode mix, display strings
- `BriefDraft` (written by the LLM): summary, insights[{statement, metric}], recommended_title, lead_skills, outlook, outlook_reason
- `MarketBrief` (assembled in Python): summary, insights[{statement, confidence, posting_count, evidence_urls}], recommendations{title, salary_band, lead_skills}, outlook{label, reason}, run_notes{questions_and_answers, searches, postings_fetched, postings_analysed, assumptions}, sources[]
- `brief.render_markdown()` is a plain Python template, so no LLM is involved in producing the Markdown.

The confidence level, posting count and salary band are set by Python from `metric`. The LLM can't produce them.

**LLM calls** (`scout/llm.py`): `structured(Schema, fast=False)` returns `model.with_structured_output(Schema).with_retry(stop_after_attempt=2).with_fallbacks([other_model.with_structured_output(Schema)])`. That one helper covers retries and the fallback model.

---

## 5. API (`scout/api.py`)

| Endpoint | What it does |
|---|---|
| `POST /api/runs` | Takes `{role, location, seniority?, work_mode?, currency?, review_plan, user_id}`, creates a `thread_id` and streams SSE |
| `POST /api/runs/{thread_id}/resume` | Takes `{answers: [...]}` or `{plan: SearchPlan}` and streams SSE |
| `GET /api/runs/{thread_id}` | Returns the saved state (status, pending pause, brief), so a page refresh doesn't lose the run |
| `GET /api/health` | Render's health check |
| `/` | Serves the built UI from `web/dist` |

The server streams `graph.astream(..., stream_mode=["updates", "custom"])` and sends these events:
`node` (step started or finished), `progress` (live counts sent from inside nodes with `get_stream_writer()`), `interrupt` (the pause and its questions or plan), `brief` (the JSON and Markdown), and `error`.

Input is checked with Pydantic, including length limits. An optional `ACCESS_CODE` environment variable can protect the public demo so strangers can't spend your API credits.

---

## 6. UI plan (`web/`)

Three screens with `AnimatePresence` transitions between them. `MotionConfig reducedMotion="user"` respects the system's reduced-motion setting.

1. **Request.** A centred card with role, location, an optional details section (seniority, work mode, currency) and a "Review search plan" toggle. On submit the page fades to the run, whose header chip shows the request.
2. **Run.** A vertical timeline of the graph steps (Understand → Clarify → Plan → Review → Fetch (attempt k/3) → Screen → Analyse (batch i/n) → Brief). Each step animates from pending to active (shimmer text) to done (the checkmark pops in). The fetch step shows a counter that rolls up as postings arrive.
   - **Pause cards** slide in under the paused step. `ClarifyCard` shows each question with suggested-answer chips and a free-text field. `PlanReviewCard` shows editable chips for title variants and location, a days slider, and Approve.
3. **Brief.** Sections appear one after another: outlook badge (palette colours; see Visual design), summary, four KPI tiles (relevant postings, median pay, % disclosing pay, % posted in the last 7 days), a CSS bar showing the salary range (p25, median, p75), skill bars, top employers, insight cards with confidence badges and "n postings" (click to see the source postings), recommendations, a run-notes accordion, Download JSON and Markdown buttons, and New search.

### Visual design (decided 2026-12-12)

Minimal premium SaaS: lots of whitespace, few elements, three colours.

| Token | Colour | Used for |
|---|---|---|
| `--paper` | off-cream `#FAF6EE` | Page background. Cards are a shade lighter (`#FFFDF8`). |
| `--ink` | warm near-black `#1F1A17` | Text (16:1 on paper). |
| `--accent` | red `#B3261E` | Primary buttons, links, focus rings, form borders on focus, the active timeline step, the loader (6.1:1 on paper; cream text on red is also 6.1:1). |
| `--line` | yellow `#E8B931` | Outlines of cards and chips, dividers, highlight marks behind key numbers. |

Yellow on cream is only 1.7:1, so yellow is decoration only. Anything a user must see to use the page (text, input borders, focus rings) is red or ink. If a yellow element ever has to carry text, use dark mustard `#8A6A00` (4.7:1).

**Fonts** (Google Fonts, self-hosted through Fontsource):
- **Instrument Serif** (serif, display): the page headline, the brief title, section headings, the big KPI numbers and the outlook word.
- **Caveat** (cursive, handwritten): small human touches only. The "Scout" wordmark, the agent's asides ("one quick question before I search"), notes pinned next to numbers ("only 10% show pay"), the "approved" stamp on the plan. Never for data, buttons, form labels or anything longer than one line.
- **Inter** (sans, recommended third font): body text, form fields, buttons, tables and timeline labels, with tabular figures. A display serif and a cursive both read poorly at 14px in a table. To keep strictly two fonts, use the serif for body text instead.

**Motion** (`motion`; only transform and opacity are animated, so it stays at 60fps):
- Screen changes: `AnimatePresence mode="wait"` with a fade, an 8px rise and a 4px→0 blur, about 350ms, ease-out.
- Request ↔ Run: the old page fades out (0.15 s), then the new one fades in, so the two never overlap. A shared-`layoutId` morph of the card into the chip was tried and dropped: it kept the old page on screen for its whole spring, under the new one.
- Timeline: steps stagger in; the active step shows the loader and shimmer text; finished steps draw their check mark (SVG `pathLength` 0→1).
- Pause cards expand with a layout animation while a yellow outline traces around the card (SVG stroke-dashoffset). This is the signature touch.
- Brief: sections stagger in 60ms apart; KPI numbers count up; the salary bar grows from p25 to p75; skill bars grow left to right.
- Micro-interactions: buttons lift 1px on hover and scale to 0.98 on press; chips get a yellow outline on hover.
- `MotionConfig reducedMotion="user"`: with reduced motion on, everything becomes a plain fade.

**Loader:** [Loader by starc007](https://21st.dev/@starc007/components/loader) (beUi, MIT). It is one component with 17 variants (spinner, dots, bars, dot-matrix, comet, helix and more), sized by one prop, depends only on `motion`, and supports reduced motion. Use one variant, in red, for the active timeline step and the wait while the brief is written. Pick the variant from the live preview when building Phase 5 (dot-matrix suits "scanning the market"). Install with `npx shadcn@latest add "https://21st.dev/r/starc007/loader?api_key=$API_KEY_21ST"` (a free key from https://21st.dev/mcp, with a limited number of free installs a day), or copy the source from the page.

**Badges** use the palette, not traffic-light colours. Outlook: Favourable = ink on yellow, Competitive = red outline, Hard to fill = solid red. Confidence: High = solid red, Medium = red outline, Low = dashed yellow outline.

Components: shadcn (Card, Button, Input, Select, Switch, Badge, Accordion, Tooltip, Sonner) plus at most 5 from 21st.dev or Magic UI: an animated stepper or timeline, shimmer text, a number ticker, an animated input, and maybe animated tabs. The loader is chosen (see Visual design); the rest are chosen while building Phase 5. They are added with `npx shadcn@latest add <url>`. Charts are plain CSS bars, so there is no chart library.

TypeScript types are copied by hand from the Pydantic schemas into `web/src/lib/types.ts`. That's fine at this size; generate them from OpenAPI if the schemas grow.

---

## 7. Repo layout

```
joveo/
├─ scout/
│  ├─ config.py      settings (pydantic-settings): keys, model names, limits
│  ├─ schemas.py     all Pydantic models
│  ├─ state.py       ScoutState and reducers
│  ├─ llm.py         chat models and structured() (retry plus fallback)
│  ├─ prompts.py     every prompt in one place
│  ├─ adzuna.py      HTTP client (timeouts, backoff, cache) and the search_jobs @tool
│  ├─ fx.py          currency conversion (Frankfurter)
│  ├─ stats.py       pure functions: salary, quantiles, skills, recency, confidence
│  ├─ brief.py       FACTS block, figure check, MarketBrief assembly, Markdown
│  ├─ nodes.py       one function per node
│  ├─ graph.py       build_graph(): nodes, edges, routers, checkpointer, store
│  ├─ api.py         FastAPI, SSE and static file serving
│  └─ cli.py         terminal runner; --save writes to samples/
├─ tests/            stats, routing, adzuna (httpx.MockTransport), brief, whole-graph runs
├─ web/              Vite React app
├─ samples/          data-analyst-bangalore/, engineer-texas/  (brief.json, brief.md, transcript.md)
├─ .github/workflows/ci.yml   ruff and pytest
├─ Dockerfile        multi-stage: build web → python slim + uv
├─ pyproject.toml  uv.lock  .env.example  .gitignore  .dockerignore
├─ README.md  WRITEUP.md
```

---

## 8. Edge-case tests

| Case | Example input | Expected behaviour |
|---|---|---|
| More than 200 postings | Software Engineer, London | Fetch stops at the target of about 250, then runs 7 parallel batches. |
| Niche role or small location | Sommelier, Bangalore | Broadens twice, continues with what it found, and the brief says so with Low confidence. |
| Vague request | Engineer, Texas | Asks which engineering field and whether to cover the whole state or one city. |
| Vague answer | "idk, any" | Asks a second round. If the answer is still vague, it records its assumptions and continues. |
| Unsupported country | Analyst, Reykjavik | Asks for a nearby supported market. |
| Hourly salaries | Registered Nurse, Ohio | Converts hourly pay to annual and shows the count of converted postings in the notes. |
| Little salary data | Data Analyst, Bangalore | Reports the disclosure share, and salary insights get Medium or Low confidence. |
| API failure | bad Adzuna key / 429 (test with MockTransport) | Shows an error event or an error note, and the run does not crash. |
| LLM returns invalid output | — | Retries, then falls back to the other model. |

---

## 9. Implementation phases

Each phase ends in a working state that gets its own commit. Phases 1–2 are Day 1, 3–4 are Day 2, and 5–6 are Day 3.

| # | Phase | Result | Day |
|---|---|---|---|
| 1 | Foundation and data access | Real postings come back through a LangChain tool | 1 AM |
| 2 | Graph core and both pauses | The full routing works in the terminal | 1 PM |
| 3 | Analysis engine | Postings turn into verified stats | 2 AM |
| 4 | Brief, memory and hardening | The final brief and both sample runs | 2 PM |
| 5 | API and UI | The browser flow with animated transitions | 3 AM |
| 6 | Ship | Deployed app, documents, demo | 3 PM |

### Phase 1: Foundation and data access
- [x] `uv init` and dependencies: `langgraph langchain langchain-deepseek httpx pydantic-settings` (dev: `pytest ruff`); `fastapi uvicorn` are added in Phase 5
- [x] `.gitignore` (**`*.pdf`**, `.env`, `.venv/`, `node_modules/`, `web/dist/`), `.env.example`, Dropbox-ignore on `.venv`
- [x] `git init` and first commit (the user creates the GitHub repo; pushing is in Phase 6)
- [x] `config.py`, the core of `schemas.py` (`HiringRequest`, `SearchPlan`, `Posting`), and `llm.py` (pro and flash models plus `structured()` with retry and fallback)
- [x] `adzuna.py`: client with a 10s timeout, backoff on 429/5xx, a cache, and errors returned as a text summary, plus the `search_jobs` `@tool` (content_and_artifact)
- [x] `tests/test_adzuna.py` using MockTransport: a 429 followed by success; a 500 every time returns an error summary
- **Done when:** both DeepSeek models return valid structured output; flash makes a `search_jobs` call and real postings come back; the tests pass; the Adzuna limits are confirmed.

### Phase 2: Graph core and both pauses
- [x] `state.py` (`ScoutState` and reducers) and `prompts.py` (intake, plan, fetch, screen, broaden)
- [x] Nodes: `intake`, `clarify` (interrupt), `plan_search`, `review_plan` (interrupt), `fetch` (tool loop, limits, dedupe), `screen`, `broaden`
- [x] `graph.py`: wiring, `route_after_intake`, `route_after_plan`, `route_after_screen` and `MemorySaver`, with the analysis replaced by a placeholder for now
- [x] `cli.py`: streams the run, notices `__interrupt__`, asks for input, and resumes with `Command(resume=...)` on the same `thread_id`
- [x] `tests/test_routing.py`: the routers tested as pure functions, including the round and retry limits
- **Done when:** "Data Analyst, Bangalore" runs without pausing; "Engineer, Texas" pauses and resumes; a vague answer gets one more round and then an assumption; edits to the plan are used; a niche role broadens at most twice and then continues.

### Phase 3: Analysis engine
- [x] Schemas: `PostingExtraction` and `MarketStats`
- [x] `analyse_batch` node: `Send` fan-out in batches of 40, results collected through the `extractions` reducer
- [x] `stats.py`: salary normalisation (predicted salaries excluded, pay-period guess), quartiles, disclosure share, skill name merging with once-per-posting counts, recency, top employers, `confidence()`
- [x] `compute_stats` node, which must work with 0 postings
- [x] `tests/test_stats.py`
- **Done when:** the tests pass; the Bangalore stats match a hand check against 5 raw postings; "Software Engineer, London" (more than 200 postings) runs its batches in parallel.

### Phase 4: Brief, memory and hardening
- [x] `BriefDraft` (written by the LLM), `MarketBrief` (assembled in Python) and `brief.render_markdown()`
- [x] `write_brief`: format the stats as display strings → LLM → number check (retry once, then drop any insight that still fails) → Python fills in confidence, counts, salary band, run notes and sources
- [x] Long-term memory: a Store with a preferences namespace per `user_id`; intake reads the saved currency and saves it when the user gives one; `fx.py` converts and the rate goes in the run notes
- [x] Live runs against Adzuna and DeepSeek; both samples saved in `samples/` (fixed on the way: plan approval looped, skill extraction was too generic, recency was reported as a finding)
- [x] Run the cases in §8 and fix what breaks. Each live case costs about 4 Adzuna calls and about 14 are left, so upgrade the Adzuna plan first or run only the 3 most telling cases (Sommelier, Bangalore; Analyst, Reykjavik; Registered Nurse, Ohio)
- [x] Hand-check a few figures in the Bangalore brief against the raw postings in `.cache/adzuna`
- [x] `cli.py --save` writes `samples/<run>/brief.json`, `brief.md` and `transcript.md`
- **Done when:** both sample folders exist and read well; every number in `brief.md` can be found in the stats; a second run remembers the currency; no case in §8 crashes.

### Phase 5: API and UI
- [x] `api.py`: start, resume and state endpoints, a health check, SSE events (`node`, `progress`, `interrupt`, `brief`, `error`), static file serving, Pydantic input checks, optional `ACCESS_CODE`. Plan approval must resume with `{"plan": null}`, never `{}`: LangGraph reads `{}` as an empty map of interrupt ids and the run stays paused
- [x] `get_stream_writer()` progress events in `fetch` and `analyse_batch`
- [x] `web/` set up with Vite, TypeScript, Tailwind, shadcn and motion; `lib/api.ts` (SSE parsing) and `lib/types.ts`
- [x] Visual design from §6: palette tokens in the Tailwind theme, the three fonts through Fontsource, palette badges, the starc007 loader
- [x] Screens: `RequestForm` → `RunTimeline` with `ClarifyCard` and `PlanReviewCard` → `BriefView`; `AnimatePresence` with an out-then-in page fade; reduced motion respected
- [x] ~~Up to 4 more components from 21st.dev or Magic UI~~ Not needed: the timeline, ticker, trace border and badges are small hand-written components in `ui.tsx`
- **Done when:** both sample flows work end to end in the browser; refreshing during a pause brings the pause card back; an API error shows a toast message, not a blank screen.

### Phase 6: Ship
- [x] Multi-stage `Dockerfile`, `.dockerignore`, Render service with environment variables and health check
- [ ] Add the user's GitHub repo as `origin` and push every local commit
- [x] `.github/workflows/ci.yml` running ruff and pytest
- [x] `README.md`: what it does, the graph diagram from `draw_mermaid()`, setup, how to run the CLI and web app, design decisions, confidence thresholds, limitations, why DeepSeek
- [x] `WRITEUP.md` (one page)
- [ ] The 2–3 minute demo recording (the user records it)
- [ ] Final checks: a fresh clone builds by following the README; `git log` has no secrets; the PDF is not tracked
- **Done when:** the deployed link opens on a phone, a fresh clone runs, and the submission links are ready.

**Cut line if you run late, cut from the top:** UI polish → deployment → Store and FX → plan-review pause. **Never cut:** the required features (Phases 1–4), samples, README or write-up.

---

## 10. Write-up and demo outline

**WRITEUP.md** (one page): the architecture with the diagram and state table, the two pauses and how resuming works (thread_id, checkpointer, nodes re-running), honest failure modes, and what's next.

**Failure modes to admit:**
- Adzuna returns only short description snippets, so skill counts come out low.
- The hourly/monthly/annual guess can misclassify some salaries.
- The screening model can wrongly keep or drop some postings.
- Job boards that aggregate other boards cause duplicates the fingerprint misses.
- There is no talent-supply data, so the hiring outlook is an estimate from demand.
- `MemorySaver` loses everything when the server restarts.

**What's next:** a Postgres checkpointer and store, fetching full job descriptions where the terms allow, real supply-side data (LinkedIn talent insights or résumé databases), an evaluation set for brief quality, and comparing results over time.

**Demo, about 2:45 total:**
- 0:00 the problem
- 0:20 the graph diagram and state fields
- 0:50 a live run of "Engineer, Texas": pause, answer, plan review, the timeline
- 1:50 the brief: confidence tags, source links, downloads
- 2:20 three key decisions: Python computes the numbers, postings stay out of the context, Send fan-out
- 2:40 limitations

**Before the interview:** wake the Render app (the free tier sleeps), try 3 random role and location pairs (one niche, one non-US), and keep `uv run python -m scout.cli` ready in case the deployed app fails.

---

## 11. Risks to check on Day 1

- **DeepSeek isn't named in the spec.** It says "any provider (Claude, GPT or Gemini)", which reads as examples. Justify the choice in the README (cost, tool support), and note that `init_chat_model` makes switching providers an `.env` change.
- **DeepSeek structured output:** confirm `with_structured_output` works on `deepseek-v4-pro` and `deepseek-flash`. If it doesn't, use `json_mode`.
- **Adzuna limits** haven't been confirmed from official docs. The plan limits calls (at most 24 per run, worst case) and caches responses.
- **The Render free tier sleeps** after 15 minutes idle, so wake it before demos.
