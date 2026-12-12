# Run transcript

```text
$ scout 'Engineer' 'Texas' --review-plan
[intake] Engineer | Texas, United States | 2 open question(s)

The agent needs a few details:
  1. Which type of Engineer should I research?  [Software Engineer / Mechanical Engineer / Electrical Engineer / Civil Engineer]
     > Software Engineer
  2. Should I search the whole state of Texas or a specific metro area?  [Whole state (Texas) / Austin / Dallas-Fort Worth / Houston]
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
[fetch] 6 searches, 155 new unique postings
[screen] 128 relevant postings
[analyse_batch] 8 postings analysed
[analyse_batch] 40 postings analysed
[analyse_batch] 40 postings analysed
[analyse_batch] 40 postings analysed
[compute_stats] 128 relevant, 26 with disclosed pay
[write_brief] outlook Competitive, 7 insights
```
