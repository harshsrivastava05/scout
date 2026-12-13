# Talent Market Scout

A human-in-the-loop agent, built with **LangGraph** and **LangChain**, that turns a hiring
request such as *"Data Analyst, Bangalore"* into an evidence-backed market brief: how many
jobs are open, what they pay, which skills employers want, and how hard the role will be
to hire. It asks the user when the request is ambiguous, searches live postings on the
[Adzuna](https://developer.adzuna.com/) jobs API, and writes the brief as JSON and Markdown.
Every figure in the brief is computed from the postings, never by the language model.

**Live demo: https://scout.tail5a98d2.ts.net** (it asks for an access code, so the API
quota is not open to everyone; ask me for it). A brief takes about two minutes.
No code? [`/?demo`](https://scout.tail5a98d2.ts.net/?demo) replays a recorded real run
(Engineer, Texas: both questions, the plan review, the brief) in your browser with no API
calls, and [`/?demo#/run/demo-brief`](https://scout.tail5a98d2.ts.net/?demo#/run/demo-brief)
opens its finished brief.

| Asks when the request is ambiguous | Lets you edit the search plan | Writes the brief |
|---|---|---|
| ![Clarifying questions](docs/screenshots/clarify.png) | ![Plan review](docs/screenshots/plan.png) | ![Market brief](docs/screenshots/brief.png) |

## What it does

1. **Intake.** Normalises the role and location and decides whether anything is ambiguous
   ("Engineer": software, civil or mechanical? "Texas": the whole state or one city?).
2. **Clarify (pause).** If it is, the graph pauses with 1–3 questions and resumes from the
   same point with the answers. A vague answer gets one more round, then the agent proceeds
   on stated assumptions.
3. **Plan, and optionally let the user approve or edit the plan (second pause).**
4. **Fetch.** The model calls the `search_jobs` tool (title variants, pages) within a call
   budget; postings are de-duplicated across searches.
5. **Screen and, if too few are relevant, broaden** (wider location, adjacent titles, older
   postings) **at most twice**, then continue and say so in the brief.
6. **Analyse in parallel batches** (LangGraph `Send`): skills, seniority and work mode per posting.
7. **Compute the numbers in Python:** volume, recency, employers, pay quartiles and
   disclosure share in one currency and period, skills counted once per posting with
   spelling variants merged.
8. **Write the brief** with structured output, check every figure against the computed
   numbers, and attach confidence tags, posting counts, run notes and sources.

## The graph

```mermaid
graph TD;
    __start__([start]) --> intake
    intake -.->|ambiguous| clarify
    clarify --> intake
    intake -.->|clear| plan_search
    plan_search -.->|review on| review_plan
    plan_search -.->|review off| fetch
    review_plan --> fetch
    fetch --> screen
    screen -.->|too few, retries left| broaden
    broaden --> fetch
    screen -.->|enough, or retries used: Send per batch| analyse_batch
    screen -.->|nothing relevant| compute_stats
    analyse_batch --> compute_stats
    compute_stats --> write_brief
    write_brief --> __end__([end])
```

Dotted edges are conditional edges, decided by plain router functions in
[scout/graph.py](scout/graph.py).

### The state

One `TypedDict` ([scout/state.py](scout/state.py)). Nodes return only the fields they
change. Fields with a reducer (marked ＋) accumulate across loops and parallel branches;
the rest are overwritten.

| Field | Written by | What it holds |
|---|---|---|
| `request` | input, `intake` | Role, location and optional seniority, work mode and currency (`HiringRequest`); intake rewrites it as answers arrive |
| `review_plan` | input | Whether to pause for plan approval |
| `open_questions` | `intake` | 1–3 questions still blocking the search; empty means the request is clear (decision 1) |
| `clarifications` ＋ | `clarify` | Every question asked and the answer given (goes into the run notes) |
| `clarify_rounds` | `clarify` | Pauses so far, capped at 2 |
| `assumptions` | `intake` | Interpretations made without the user saying so |
| `plan` | `plan_search`, `review_plan`, `broaden` | Title variants, location, date window, target volume |
| `search_log` ＋ | `fetch` | Every `search_jobs` call: query, results, new postings, errors |
| `postings` ＋ | `fetch` | All postings by Adzuna id; the merge is the de-duplication |
| `relevant_ids` | `screen` | Postings that are the requested role; their count drives decision 2 |
| `broadens` | `broaden` | Broadened searches so far, capped at 2 |
| `extractions` ＋ | `analyse_batch` | Skills, seniority and work mode per posting, merged from the parallel batches |
| `stats` | `compute_stats` | Every number the brief may quote (`MarketStats`) |
| `brief`, `brief_markdown` | `write_brief` | The final brief as a Pydantic model and as Markdown |
| `notes` ＋ | several | Warnings and decisions that end up in the run notes |

The user id for long-term memory travels in the run context (`RunContext`), not in the
state, because it describes who is asking rather than what the agent found.

| Requirement | Where |
|---|---|
| `StateGraph` with typed state | [scout/state.py](scout/state.py), [scout/graph.py](scout/graph.py) |
| `interrupt()` + `Command(resume=...)` | `clarify` and `review_plan` in [scout/nodes.py](scout/nodes.py); resumed by [scout/cli.py](scout/cli.py) and [scout/api.py](scout/api.py) |
| Checkpointer | `InMemorySaver` (MemorySaver) in `build_graph()` |
| Conditional edges | `route_after_intake`, `route_after_plan`, `route_after_screen` |
| Tool calling | `search_jobs` `@tool` in [scout/adzuna.py](scout/adzuna.py), bound to the model in `fetch` |
| Structured output | Pydantic models in [scout/schemas.py](scout/schemas.py), via `with_structured_output` |
| Plan-approval pause | `review_plan` node |
| Parallel batches | `Send("analyse_batch", ...)` from `route_after_screen` |
| Retries and fallback model | `structured()` in [scout/llm.py](scout/llm.py) |
| Long-term memory | LangGraph `Store` remembers each user's currency (`remember_currency`) |
| Web UI that handles the pauses | [web/](web/) (React), served by [scout/api.py](scout/api.py) |

## Run it

You need API keys for **Adzuna** (free app at developer.adzuna.com) and **DeepSeek**
(platform.deepseek.com). Copy the template and fill it in:

```bash
cp .env.example .env
```

### Option 1: Docker (one command, any OS)

```bash
docker build -t scout .
docker run --rm -p 8000:8000 --env-file .env scout
```

Open http://localhost:8000.

### Option 2: Python and Node directly

```bash
uv sync                                    # Python 3.12 dependencies
uv run uvicorn scout.api:app --port 8000   # API (and the built UI, if web/dist exists)

cd web && npm install && npm run dev       # UI with hot reload on http://localhost:5173
```

### Deploying it

- **Render:** `render.yaml` is a Blueprint (New → Blueprint, pick the repo, fill in the keys).
- **Any Docker host, with no open ports:** `deploy/compose.yaml` runs Scout behind
  Tailscale Funnel, which gives it a public `https://scout.<tailnet>.ts.net` address over
  an outbound-only connection. Put the keys in `.env`, sign the box in to Tailscale once
  with `docker compose -f deploy/compose.yaml run --rm login`, then run
  `docker compose -f deploy/compose.yaml up -d --build`.

Set `ACCESS_CODE` on a public deployment so strangers cannot spend your API quota.

### The terminal version

```bash
uv run python -m scout.cli "Data Analyst" "Bangalore"
uv run python -m scout.cli "Engineer" "Texas" --review-plan --save samples/engineer-texas
```

The CLI asks the agent's questions at the prompt and resumes the same thread.
`--save` writes `brief.json`, `brief.md` and `transcript.md`.

### Tests

```bash
uv run pytest      # the LLM, Adzuna and FX are faked, so no keys are needed
uv run ruff check .
```

The tests cover the routers and their limits, stats and salary normalisation, the
figure check, whole runs through both pauses (including a rejected reply and a refresh),
the HTTP API and its event stream, and the model fallback.

## Configuration

| Variable | Required | What it does |
|---|---|---|
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | yes | Adzuna credentials |
| `DEEPSEEK_API_KEY` | yes | LLM provider key |
| `LLM_MODEL`, `LLM_FAST_MODEL` | no | `provider:model` strings for `init_chat_model`; default `deepseek:deepseek-v4-pro` and `deepseek:deepseek-flash`. Switching to Claude, GPT or Gemini is a `.env` change plus that provider's LangChain package. |
| `ACCESS_CODE` | no | If set, the web UI asks for it before a run spends API quota (for public deployments) |
| `ADZUNA_CACHE_DIR` | no | Save Adzuna responses to disk so local reruns cost no quota |
| `ADZUNA_OFFLINE` | no | Replay only saved responses; never call Adzuna (UI work, demos) |

## Design decisions

**The model never supplies a number.** Python computes every statistic. The brief writer
sees a `FACTS` block of pre-formatted figures and writes only the words. Every number in
its output is then matched against `FACTS`; a finding with an unmatched figure is retried
once and then dropped with a note. Posting counts, confidence tags, the salary band and
the sources are filled in by code, not by the model.

**Postings never pass through the model's context during search.** The tool returns a
one-line summary to the model and the postings themselves as an artifact
(`response_format="content_and_artifact"`), which go straight into state.

**Every loop is bounded.** At most 2 clarification rounds, 3 model turns and 6 searches per
fetch, and 2 broadenings. Every run terminates.

**A failed step can be retried without starting over.** If a step still fails after the
model retries and fallback (a provider outage, say), the run stops with an error and the UI
offers *Try again*. The checkpointer has kept every finished step, so
`POST /api/runs/{id}/retry` streams `None` into the graph and only the failed step runs again.

**Pauses validate what comes back.** `interrupt(..., response_schema=...)` checks the
user's reply against a Pydantic model; a malformed reply is refused, nothing is saved, and
the same question is shown again.

**Confidence thresholds** (per insight, based on the number of postings behind it):

| Tag | Rule | Why |
|---|---|---|
| High | 30 or more postings | Enough that a share or median moves little if a few postings change |
| Medium | 10 to 29 | Indicative; share with a caveat |
| Low | under 10 | Directional only |

Pay evidence counts as *mixed* when the middle 50% spans more than the median itself, and
mixed evidence drops the tag one level. The same 30-posting threshold decides whether the
agent broadens the search.

**Duplicates are removed twice over.** A posting is dropped if another has the same title,
employer and place (a repost on another board) or the same title, employer and ad text (one
ad syndicated to many towns: one Ohio hospital's ad appeared under 20 suburbs).

**Employer names are merged** before counting ("Johnson & Johnson", "Johnson and
Johnson" and "Acme, Inc." vs "Acme"), so distinct-employer counts are not inflated.
Breakdowns (seniority, work mode) always state the share that is *not stated*, and skill
findings are rated on the number of postings that name any specific skill, not on all
postings read.

**Salary handling.** Only employer-disclosed pay counts; Adzuna's own salary estimates are
excluded and counted in the notes. Figures are normalised to annual pay (values that can
only be hourly or monthly for that currency are converted and counted). If the user asks
for another currency, pay is converted at the ECB reference rate (Frankfurter API) and the
rate is recorded in the brief.

**Hiring outlook** is chosen by the model from the FACTS using a fixed rubric in
[scout/prompts.py](scout/prompts.py), with a one-line reason that must cite FACTS figures.
Postings show demand, not talent supply, so each rating is mapped to demand signals:

| Rating | Definition (from the brief spec) | Demand signals the model looks for |
|---|---|---|
| Favourable | Plenty of talent relative to demand | Modest volume from a handful of employers, generalist skills |
| Competitive | Many employers chasing the same profile | Many postings spread across many employers, much of it recent |
| Hard to fill | Scarce talent or high demand | Specialised or senior skills, long-open postings, premium pay, or bulk hiring (one employer with dozens of openings); also forced when nothing was found |

## Samples

| Folder | Request | What it shows |
|---|---|---|
| [samples/data-analyst-bangalore](samples/data-analyst-bangalore/brief.md) | Data Analyst, Bangalore | Clear request: no pause; 57 relevant postings, rated Competitive |
| [samples/engineer-texas](samples/engineer-texas/brief.md) | Engineer, Texas | Ambiguous: two clarifying questions (which engineer, which part of Texas), then plan approval |
| [samples/edge-cases/registered-nurse-ohio](samples/edge-cases/registered-nurse-ohio/brief.md) | Registered Nurse, Ohio | Over 200 postings in parallel batches; one employer hiring in bulk, rated Hard to fill; one ad syndicated to 20 suburbs counted once |
| [samples/edge-cases/sommelier-bangalore](samples/edge-cases/sommelier-bangalore/brief.md) | Sommelier, Bangalore | Niche role: nothing in Bangalore or Karnataka, broadened twice to all of India and adjacent titles; 5 postings, and the brief says where they came from |

Each folder has `brief.json`, `brief.md` and `transcript.md` (the questions asked and the answers given).

## Known limitations

- **Demand only.** Postings show employer demand, not candidate supply, so the hiring
  outlook is a demand-side estimate.
- **Short snippets.** Adzuna returns about 500 characters of each posting, so skill shares
  are lower bounds and tool names in long descriptions are missed.
- **One source.** Only Adzuna is searched; coverage varies by country and role (no
  sommelier postings in India at all, for example).
- **Pay disclosure is thin in some markets** (about 10% of Bangalore postings), so pay
  bands there carry Low confidence.
- **Templated ads count once.** Identical ads from one employer for genuinely separate
  openings in different towns are counted as one posting, the conservative choice.
- **In-memory state.** Checkpoints, the Store and the API's event logs live in process
  memory; a restart forgets paused runs. Swapping in the Postgres checkpointer and store
  fixes that.
- **Adzuna quota.** New Adzuna apps get only a small number of test calls; a paid plan is
  needed for regular use.

## Write-up

[WRITEUP.md](WRITEUP.md): architecture, the human-in-the-loop design, failure modes and
what comes next, on one page.

## Project layout

```
scout/
  config.py    settings from .env, and the agent's fixed limits
  schemas.py   every Pydantic model: request, plan, posting, stats, brief
  state.py     the graph state and its reducers
  prompts.py   every prompt, in one place
  llm.py       chat models; structured() with retry and fallback
  adzuna.py    resilient Adzuna client and the search_jobs tool
  fx.py        currency conversion
  stats.py     pure functions: salary normalisation, quartiles, skills, confidence
  nodes.py     one function per graph node
  graph.py     build_graph(): nodes, edges, routers, checkpointer, store
  brief.py     FACTS block, figure check, brief assembly, Markdown
  api.py       FastAPI: runs, SSE event stream, resume; serves the UI
  cli.py       terminal runner
web/           React + Tailwind + motion UI
tests/         pytest suite (no keys needed)
samples/       saved runs
deploy/        Docker Compose behind Tailscale Funnel (any host, no open ports)
```
