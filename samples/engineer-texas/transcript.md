# Run transcript

```text
$ scout 'Engineer' 'Texas' --review-plan
[intake] Engineer | Texas, United States | 2 open question(s)

The agent needs a few details:
  1. Which kind of engineer should I research?  [Software Engineer / Mechanical Engineer / Electrical Engineer / Civil Engineer]
     > Software Engineer
  2. Which part of Texas should I focus on?  [All of Texas (statewide) / Austin / Houston / Dallas]
     > Whole state
[clarify] done
[intake] Software Engineer | Texas, United States | 0 open question(s)
[plan_search] ['Software Engineer', 'Software Developer', 'Software Programmer'] in Texas (us), last 30d

Proposed search plan:
{
  "country": "us",
  "where": "Texas",
  "title_variants": [
    "Software Engineer",
    "Software Developer",
    "Software Programmer"
  ],
  "max_days_old": 30,
  "target_postings": 150
}
Enter to approve, or paste an edited plan as one line of JSON:
> 
[review_plan] done
[fetch] 4 searches, 185 new unique postings
[screen] 133 relevant postings
[analyse_batch] 13 postings analysed
[analyse_batch] 40 postings analysed
[analyse_batch] 40 postings analysed
[analyse_batch] 40 postings analysed
[compute_stats] 133 relevant, 20 with disclosed pay
[write_brief] outlook Competitive, 7 insights
```
