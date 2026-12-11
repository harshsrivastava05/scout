# Run transcript

```text
$ scout 'Engineer' 'Texas' --review-plan
[intake] Engineer | Texas, United States | 2 open question(s)

The agent needs a few details:
  1. Which type of engineer should I research?  [Software Engineer / Mechanical Engineer / Civil Engineer / Electrical Engineer]
     > Software Engineer
  2. Should I research the whole state of Texas or focus on one metro area?  [Whole state / Austin / Houston / Dallas-Fort Worth]
     > Whole state
[clarify] done
[intake] Software Engineer | Texas, United States | 0 open question(s)
[plan_search] ['Software Engineer', 'Software Developer', 'Software Development Engineer', 'Programmer Analyst'] in Texas (us), last 30d

Proposed search plan:
{
  "country": "us",
  "where": "Texas",
  "title_variants": [
    "Software Engineer",
    "Software Developer",
    "Software Development Engineer",
    "Programmer Analyst"
  ],
  "max_days_old": 30,
  "target_postings": 150
}
Enter to approve, or paste an edited plan as one line of JSON:
> 
[review_plan] done
[fetch] 4 searches, 157 new unique postings
[screen] 134 relevant postings
[analyse_batch] 40 postings analysed
[analyse_batch] 40 postings analysed
[analyse_batch] 40 postings analysed
[analyse_batch] 14 postings analysed
[compute_stats] 134 relevant, 30 with disclosed pay
[write_brief] outlook Competitive, 7 insights
```
