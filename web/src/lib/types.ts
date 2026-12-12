// Hand-copied from scout/schemas.py (only the fields the UI reads).
// Fine at this size; generate from the OpenAPI schema if the models grow.

export type Confidence = "High" | "Medium" | "Low";
export type OutlookRating = "Favourable" | "Competitive" | "Hard to fill";

export interface HiringRequest {
  role: string;
  location: string;
  seniority?: string | null;
  work_mode?: string | null;
  currency?: string | null;
}

export interface Count {
  name: string;
  count: number;
  share: number;
}

export interface SalaryStats {
  currency: string;
  disclosed: number;
  disclosure_share: number;
  predicted_excluded: number;
  converted_hourly: number;
  converted_monthly: number;
  p25: number | null;
  median: number | null;
  p75: number | null;
  minimum: number | null;
  maximum: number | null;
  converted_from: string | null;
  fx_rate: number | null;
  fx_date: string | null;
}

export interface MarketStats {
  market: string;
  fetched: number;
  relevant: number;
  analysed: number;
  median_age_days: number | null;
  posted_last_7_days: number;
  distinct_employers: number;
  top_employers: Count[];
  top_titles: Count[];
  salary: SalaryStats;
  skills: Count[];
  skills_named: number;
  seniority_mix: Count[];
  work_mode_mix: Count[];
}

export interface Insight {
  statement: string;
  basis: string;
  postings: number;
  confidence: Confidence;
}

export interface SalaryBand {
  currency: string;
  low: number;
  median: number;
  high: number;
  postings: number;
  confidence: Confidence;
}

export interface QA {
  question: string;
  answer: string;
}

export interface SourcePosting {
  id: string;
  title: string;
  company: string | null;
  location: string | null;
  posted: string | null;
  url: string | null;
}

export interface MarketBrief {
  role: string;
  location: string;
  market: string;
  generated_at: string;
  summary: string;
  outlook: { rating: OutlookRating; reason: string };
  insights: Insight[];
  recommendations: { job_title: string; salary_band: SalaryBand | null; lead_skills: string[] };
  stats: MarketStats;
  run_notes: {
    questions_and_answers: QA[];
    assumptions: string[];
    searches: string[];
    broadened_searches: number;
    postings_fetched: number;
    postings_relevant: number;
    postings_analysed: number;
    notes: string[];
  };
  sources: SourcePosting[];
}

export interface SearchPlan {
  country: string;
  where: string;
  title_variants: string[];
  max_days_old: number;
  target_postings: number;
}

export interface Question {
  question: string;
  options: string[];
}

export type Pause =
  | { kind: "clarify"; questions: Question[] }
  | { kind: "review_plan"; plan: SearchPlan };

export interface SearchProgress {
  kind: "search";
  query: string;
  returned: number;
  new: number;
  error: string | null;
  unique: number;
  target: number;
}

/** One server-sent event, with its position in the run's event log. */
export type RunEvent = { id: number } & (
  | { event: "step"; node: string; status: "started" | "done"; [key: string]: unknown }
  | ({ event: "progress" } & SearchProgress)
  | ({ event: "pause" } & Pause)
  | { event: "brief"; brief: MarketBrief; markdown: string }
  | { event: "error"; message: string; recoverable: boolean }
);
