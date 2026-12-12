# Talent Market Scout

A human-in-the-loop agent, built with **LangGraph** and **LangChain**, that turns a hiring
request such as *"Data Analyst, Bangalore"* into an evidence-backed market brief: how many
jobs are open, what they pay, which skills employers want, and how hard the role will be
to hire. It asks the user when the request is ambiguous, searches live postings on the
[Adzuna](https://developer.adzuna.com/) jobs API, and writes the brief as JSON and Markdown.
Every figure in the brief is computed from the postings, never by the language model.

![The run timeline with a clarifying question](docs/screenshots/clarify.png)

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
[scout/graph.py](scout/graph.py). The state is one `TypedDict`
([scout/state.py](scout/state.py)); list fields such as `search_log` and `extractions` use
reducers so parallel batches and repeated searches merge instead of overwriting.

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

## Samples

| Folder | Request | What it shows |
|---|---|---|
| [samples/data-analyst-bangalore](samples/data-analyst-bangalore/brief.md) | Data Analyst, Bangalore | Clear request: no pause |
| [samples/engineer-texas](samples/engineer-texas/brief.md) | Engineer, Texas | Ambiguous: two clarifying questions, then plan approval |
| [samples/edge-cases/registered-nurse-ohio](samples/edge-cases/registered-nurse-ohio/brief.md) | Registered Nurse, Ohio | Large volume, hourly and weekly pay annualised by the source |
| [samples/edge-cases/sommelier-bangalore](samples/edge-cases/sommelier-bangalore/brief.md) | Sommelier, Bangalore | Niche role: broadened twice, nothing found, and the brief says so |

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
```
