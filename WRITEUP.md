# Talent Market Scout: write-up

## Architecture

One LangGraph `StateGraph`: ten nodes over a typed state, checkpointed by `InMemorySaver`.
Each node does one job, and plain router functions make the three decisions:

- **Is the request clear?** If `intake` left open questions and fewer than 2 rounds were
  asked, go to `clarify`; otherwise go to `plan_search`.
- **Review the plan?** If the user asked to, pause in `review_plan`; otherwise `fetch`.
- **Enough postings?** Below 30 relevant postings with broadenings left, go to `broaden`
  and fetch again. Otherwise `Send` one `analyse_batch` per 40 postings (run in parallel),
  then `compute_stats` and `write_brief`.

The model handles language: normalising the request, choosing title variants, calling the
`search_jobs` tool, judging relevance and reading skills from snippets. Python does the
arithmetic: pay normalisation, quartiles, shares and confidence. The brief writer gets a
FACTS block and may only quote it. A finding with a figure that isn't in FACTS is retried
once, then dropped. Posting counts and confidence tags are attached by code. That split is
what makes every number trace back to postings.

## Human in the loop

Two `interrupt()` points, `clarify` and `review_plan`, each with a `response_schema`, so a
malformed reply is refused and the same pause is shown again. A vague answer ("whatever you
think") gets one more round, then the agent proceeds and records its assumption. In plan
review the user can change titles, location, date window and target volume.

The same thread resumes with `Command(resume=...)` from the CLI, the HTTP API or the web UI.
The UI follows a server-sent event log that replays from any event id, so refreshing the
page mid-run or mid-pause rebuilds the same screen. A LangGraph `Store` remembers each
user's currency across runs.

## Failure modes

**What the agent gets wrong, and why:**

- **Skills are under-counted.** Adzuna returns about 500 characters per posting, mostly
  company boilerplate, so only about half the postings name any specific skill and a
  staple like SQL can show up in under 10% of them. The brief states how many postings
  named a skill and rates skill findings on that number, but the shares are lower bounds.
- **Relevance is the model's judgement.** Screening reads titles and employers only, so
  borderline titles ("Clinical Data Analyst") can be kept in one run and dropped in the
  next; counts move by a few postings between runs.
- **Duplicates slip through, or merge too much.** Reposts and one ad syndicated to many
  towns are caught by fingerprints, but one ad posted under "J&J Family of Companies" and
  "Johnson & Johnson" still counts twice, and identical template ads for genuinely
  separate openings count once.
- **The outlook is demand-only.** Without candidate-supply data, "Favourable" (plenty of
  talent) can't really be shown, so briefs lean towards "Competitive". The brief says so.
- **Pay is thin and unfiltered.** Often only 10–20% of postings disclose pay, and the range
  shows the raw minimum and maximum, so one outlier can stretch it.
- **Only numbers are checked, not wording.** The figure check stops invented numbers, not
  an unsupported phrase like "strong competition"; integers up to 10 pass unchecked.

**What keeps a failure from crashing the run:** Adzuna rate limits, 5xx errors and timeouts
get 3 attempts with backoff, then the failed search is noted and the run continues (error
text never includes the key). Malformed or missing model output gets 2 attempts on the main model,
then the fast model; if that fails too, *Try again* re-runs only the failed step from its
checkpoint. Every loop is capped: 2 clarifying rounds, 3 tool turns and 6 searches per
fetch, and 2 broadenings. If nothing is found, the brief says so instead of failing. Tests
cover each path.

## What's next

1. **Persistent state:** Postgres checkpointer and store, so paused runs survive restarts.
2. **Full posting text** from a second source, for reliable skill shares.
3. **Supply data** (candidate profile counts), so the outlook measures difficulty, not
   just demand.
4. **An evaluation set:** 20–30 role and location pairs with hand-checked figures, replayed
   in CI from recorded Adzuna responses (the offline cache already supports this).
5. **Trends:** store each run's stats, so a rerun can say "postings up 20% since last month".
