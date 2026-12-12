# Run transcript

```text
$ scout 'Sommelier' 'Bangalore' --review-plan
[intake] Sommelier | Bangalore, India | 0 open question(s)
[plan_search] ['Sommelier', 'Wine Sommelier', 'Wine Steward'] in Bangalore (in), last 60d

Proposed search plan:
{
  "country": "in",
  "where": "Bangalore",
  "title_variants": [
    "Sommelier",
    "Wine Sommelier",
    "Wine Steward"
  ],
  "max_days_old": 60,
  "target_postings": 60
}
Enter to approve, or paste an edited plan as one line of JSON:
> {"country":"in","where":"Bangalore","title_variants":["Sommelier","Wine Steward"],"max_days_old":60,"target_postings":80}
[review_plan] ['Sommelier', 'Wine Steward'] in Bangalore (in), last 60d
[fetch] 2 searches, 0 new unique postings
[screen] 0 relevant postings
[broaden] ['Sommelier', 'Wine Steward', 'Wine Sommelier', 'Wine Specialist'] in Karnataka (in), last 90d
[fetch] 4 searches, 0 new unique postings
[screen] 0 relevant postings
[broaden] ['Sommelier', 'Wine Steward', 'Wine Specialist', 'Wine Consultant'] in whole country (in), last 90d
[fetch] 4 searches, 0 new unique postings
[screen] 0 relevant postings
[compute_stats] 0 relevant, 0 with disclosed pay
[write_brief] outlook Hard to fill, 0 insights
```
