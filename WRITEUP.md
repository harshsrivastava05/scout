# Talent Market Scout: write-up

## Architecture

The agent is one LangGraph `StateGraph` with ten nodes over a typed state, checkpointed by
`InMemorySaver`. Each node does one job, and three plain router functions make the decisions:

- **Is the request clear?** `intake` asks the model for a normalised request and any blocking
  ambiguities. If there are open questions and fewer than 2 rounds have been asked, the graph
  goes to `clarify`; otherwise it goes on to `plan_search`.
- **Should the user see the plan?** If plan review is on, the graph pauses in `review_plan`;
  otherwise it goes straight to `fetch`.
- **Are there enough postings?** Below 30 relevant postings, with fewer than 2 broadenings
  so far, it goes to `broaden` and back to `fetch`. Otherwise it fans out one `Send` per
  40 postings to `analyse_batch`, which runs in parallel, then to `compute_stats` and
  `write_brief`.

The language model handles language: normalising the request, choosing title variants,
calling the `search_jobs` tool, judging relevance and pulling skills from snippets. Python
does the arithmetic: salary normalisation, quartiles, shares, confidence and the figure
check. This split is what makes "every number traces back to real postings" true. The
brief writer receives a FACTS block and may only quote it. Any figure it writes that is
not in FACTS gets one retry, and after that the finding is dropped with a note. Posting
counts and confidence tags are attached by code. Every model call returns a Pydantic
schema via `with_structured_output`.

## Human in the loop

There are two `interrupt()` points, `clarify` and `review_plan`. Both pass a
`response_schema`, so LangGraph validates the reply before the node accepts it.

- **A malformed reply** is refused, nothing is saved, and the same pause is shown again.
- **A vague answer** ("whatever you think") leaves the question open for one more round.
  After that the agent proceeds and records its assumption in the brief.
- **Plan review** lets the user remove or add titles, change the location, the posting age
  window and the target volume, or approve the plan as it is.

The same thread resumes with `Command(resume=...)` from three front ends: the CLI, the
HTTP API (`POST /resume`) and the React UI. The UI follows a server-sent event log that
can be replayed from any event id, so a page refresh mid-run or mid-pause rebuilds the
same screen. A long-term LangGraph `Store` remembers each user's preferred currency
across runs.

## Failure modes and how they are handled

| Failure | Handling |
|---|---|
| Adzuna 429 or 5xx, timeouts | 3 attempts with exponential backoff; a failed search is logged in the run notes and the run continues with what it has. Error text never includes the request URL, which carries the key |
| The model returns invalid structured output | 2 attempts on the main model, then the fast model |
| The model loops on tool calls | At most 3 model turns and 6 searches per fetch |
| Too few postings | Broaden (wider area, adjacent titles, older postings) at most twice, then write an honest brief, empty if needed, that says why |
| Hourly, weekly or monthly pay | Annualised and counted; Adzuna salary estimates excluded and counted |
| Duplicate postings | De-duplicated by id across searches; employer spellings merged ("Johnson & Johnson" = "Johnson and Johnson") |
| More than 200 postings | Parallel `Send` batches keep each prompt small |
| A model figure not backed by data | Retried once, then dropped; a summary sentence with an unsupported figure is removed |
| Server restart mid-run | The UI says the run is gone and offers a new search (state is in memory; see below) |

## What's next

1. **Persistent state.** Swap `InMemorySaver` and the in-memory `Store` for the Postgres
   versions, so paused runs survive a restart and the API can scale beyond one process.
2. **Full posting text.** Adzuna gives about 500 characters per posting, mostly company
   boilerplate, so few postings name a specific skill. A second source with full
   descriptions would make the skill shares much more reliable.
3. **Supply side.** Postings show demand only. Adding candidate supply (for example
   profile counts) would turn the outlook from a demand estimate into a real
   difficulty score.
4. **Evaluation set.** Keep 20–30 role/location pairs with hand-checked figures and run
   them in CI against the recorded Adzuna responses (the offline cache already supports
   this), with an LLM judge for wording quality.
5. **Trends.** Store each run's stats, so a repeat run can say "postings up 20% since
   last month".
