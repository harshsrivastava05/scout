import { AnimatePresence, motion } from "motion/react";
import { useState, type ReactNode } from "react";
import { MARKETS, download, money, pct, slug } from "../lib/format";
import type { MarketBrief, SalaryStats } from "../lib/types";
import { Aside, Button, Card, ConfidenceBadge, EASE_OUT, OutlookBadge, Ticker } from "./ui";

const section = {
  hidden: { opacity: 0, y: 14 },
  show: { opacity: 1, y: 0, transition: { duration: 0.55, ease: EASE_OUT } },
};

function Section({ title, aside, children }: { title?: string; aside?: string; children: ReactNode }) {
  return (
    <motion.section variants={section} className="mt-12">
      {aside && <Aside className="mb-1 text-xl">{aside}</Aside>}
      {title && <h2 className="mb-4 font-serif text-3xl tracking-tight">{title}</h2>}
      {children}
    </motion.section>
  );
}

function Kpi({ label, value, sub }: { label: string; value: ReactNode; sub: string }) {
  return (
    <Card className="p-5">
      <p className="text-xs font-medium tracking-wide text-muted uppercase">{label}</p>
      <p className="mt-2 font-serif text-4xl leading-none tracking-tight">{value}</p>
      <p className="mt-2 text-sm text-muted">{sub}</p>
    </Card>
  );
}

function SalaryRange({ pay }: { pay: SalaryStats }) {
  if (pay.median == null || pay.minimum == null || pay.maximum == null) return null;
  const span = pay.maximum - pay.minimum || 1;
  const at = (v: number | null) => `${(((v ?? pay.minimum!) - pay.minimum!) / span) * 100}%`;
  return (
    <Card className="p-6">
      <div className="relative h-12">
        <div className="absolute top-1/2 h-px w-full -translate-y-1/2 bg-line" />
        <motion.div
          className="absolute top-1/2 h-4 origin-left -translate-y-1/2 rounded-full border border-accent bg-accent-soft"
          style={{ left: at(pay.p25), width: `calc(${at(pay.p75)} - ${at(pay.p25)})` }}
          initial={{ scaleX: 0 }}
          whileInView={{ scaleX: 1 }}
          viewport={{ once: true }}
          transition={{ duration: 0.9, ease: EASE_OUT, delay: 0.1 }}
        />
        <motion.div
          className="absolute top-1/2 h-8 w-0.5 -translate-y-1/2 rounded-full bg-accent"
          style={{ left: at(pay.median) }}
          initial={{ opacity: 0, scaleY: 0 }}
          whileInView={{ opacity: 1, scaleY: 1 }}
          viewport={{ once: true }}
          transition={{ duration: 0.5, ease: EASE_OUT, delay: 0.7 }}
        />
      </div>
      <div className="tabular mt-3 flex flex-wrap justify-between gap-y-2 text-xs text-muted">
        <span>{money(pay.minimum, pay.currency)}</span>
        <span className="order-last w-full text-center text-ink sm:order-none sm:w-auto">
          median <strong className="font-semibold text-accent">{money(pay.median, pay.currency)}</strong>
          {" · "}middle 50% {money(pay.p25, pay.currency)} to {money(pay.p75, pay.currency)}
        </span>
        <span>{money(pay.maximum, pay.currency)}</span>
      </div>
      <p className="mt-4 text-sm text-muted">
        Annual pay from the {pay.disclosed} postings whose employer published it
        {pay.predicted_excluded ? `; ${pay.predicted_excluded} Adzuna estimates left out` : ""}
        {pay.converted_from
          ? `; converted from ${pay.converted_from} at ${pay.fx_rate} (ECB, ${pay.fx_date})`
          : ""}
        .
      </p>
    </Card>
  );
}

function Bars({ items, denominator }: { items: { name: string; count: number; share: number }[]; denominator: string }) {
  const top = items[0]?.share || 1;
  return (
    <ul className="space-y-2.5">
      {items.map((item, i) => (
        <li
          key={item.name}
          className="grid grid-cols-[minmax(0,1fr)_4.5rem_auto] items-center gap-3 text-sm sm:grid-cols-[minmax(0,10rem)_1fr_auto]"
        >
          <span className="truncate text-ink" title={item.name}>
            {item.name}
          </span>
          <div className="h-2 overflow-hidden rounded-full bg-line-soft">
            <motion.div
              className="h-full origin-left rounded-full bg-accent"
              style={{ width: `${(item.share / top) * 100}%` }}
              initial={{ scaleX: 0 }}
              whileInView={{ scaleX: 1 }}
              viewport={{ once: true }}
              transition={{ duration: 0.7, ease: EASE_OUT, delay: i * 0.05 }}
            />
          </div>
          <span className="tabular w-14 text-right text-muted sm:w-24">
            {item.count} · {pct(item.share)}
          </span>
        </li>
      ))}
      <li className="pt-1 text-xs text-muted">Share of {denominator}; each posting counted once.</li>
    </ul>
  );
}

function Disclosure({ title, children }: { title: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="border-b border-line/70">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex w-full cursor-pointer items-center justify-between py-4 text-left font-medium hover:text-accent"
      >
        {title}
        <motion.span animate={{ rotate: open ? 45 : 0 }} className="text-xl text-accent" aria-hidden>
          +
        </motion.span>
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.35, ease: EASE_OUT }}
            className="overflow-hidden"
          >
            <div className="pb-5 text-sm leading-relaxed text-ink">{children}</div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

export function BriefView({
  brief,
  markdown,
  onNewSearch,
}: {
  brief: MarketBrief;
  markdown: string;
  onNewSearch: () => void;
}) {
  const s = brief.stats;
  const pay = s.salary;
  const rec = brief.recommendations;
  const notes = brief.run_notes;
  const [allSources, setAllSources] = useState(false);
  const titleUse = s.top_titles.find((t) => t.name.toLowerCase() === rec.job_title.toLowerCase());
  const file = `${slug(brief.role)}-${slug(brief.location)}`;
  const date = new Date(brief.generated_at).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });

  return (
    <motion.article
      initial="hidden"
      animate="show"
      variants={{ show: { transition: { staggerChildren: 0.08 } } }}
      className="pb-24"
    >
      <motion.header variants={section}>
        <Aside className="-rotate-1">your market brief</Aside>
        <h1 className="mt-2 font-serif text-5xl leading-[1.05] tracking-tight sm:text-6xl">
          {brief.role}, <span className="text-accent italic">{brief.location}</span>
        </h1>
        <p className="mt-3 text-sm text-muted">
          {MARKETS[brief.market] ?? brief.market} · {s.relevant} relevant postings · {date}
        </p>
      </motion.header>

      <motion.div variants={section} className="mt-8">
        <Card className="flex flex-col gap-3 p-6 sm:flex-row sm:items-center sm:gap-5">
          <div className="shrink-0">
            <p className="text-xs font-medium tracking-wide text-muted uppercase">Hiring outlook</p>
            <div className="mt-2">
              <OutlookBadge rating={brief.outlook.rating} />
            </div>
          </div>
          <p className="font-serif text-xl leading-snug sm:border-l sm:border-line sm:pl-5">
            {brief.outlook.reason}
          </p>
        </Card>
      </motion.div>

      <motion.div variants={section} className="mt-4 grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Kpi
          label="Relevant postings"
          value={<Ticker value={s.relevant} format={(n) => Math.round(n).toLocaleString("en-US")} />}
          sub={`of ${s.fetched} fetched · ${s.distinct_employers} employers`}
        />
        <Kpi
          label="Median pay"
          value={
            pay.median != null ? (
              <span className="text-[0.8em]">
                <Ticker value={pay.median} format={(n) => money(n, pay.currency)} />
              </span>
            ) : (
              "Not shown"
            )
          }
          sub={pay.median != null ? "a year, employer-disclosed" : "no posting disclosed pay"}
        />
        <Kpi
          label="Disclose pay"
          value={<Ticker value={pay.disclosure_share * 100} format={(n) => `${Math.round(n)}%`} />}
          sub={`${pay.disclosed} of ${s.relevant} postings`}
        />
        <Kpi
          label="Posted this week"
          value={
            <Ticker
              value={s.relevant ? (s.posted_last_7_days / s.relevant) * 100 : 0}
              format={(n) => `${Math.round(n)}%`}
            />
          }
          sub={s.median_age_days != null ? `median age ${s.median_age_days} days` : "no postings"}
        />
      </motion.div>

      <Section title="Summary">
        <p className="max-w-3xl text-lg leading-relaxed text-ink">{brief.summary}</p>
      </Section>

      {brief.insights.length > 0 && (
        <Section title="What the postings say">
          <ul className="space-y-3">
            {brief.insights.map((insight) => (
              <li key={insight.statement}>
                <Card className="flex items-start gap-4 p-5">
                  <p className="flex-1 leading-relaxed">{insight.statement}</p>
                  <div className="flex shrink-0 flex-col items-end gap-1.5">
                    <ConfidenceBadge level={insight.confidence} />
                    <span className="tabular text-xs text-muted">{insight.postings} postings</span>
                  </div>
                </Card>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section title="Recommendations" aside="what i'd put in the ad">
        <div className="grid gap-4 md:grid-cols-3">
          <Card className="p-5">
            <p className="text-xs font-medium tracking-wide text-muted uppercase">Job title</p>
            <p className="mt-2 font-serif text-2xl leading-tight">{rec.job_title}</p>
            {titleUse && (
              <p className="mt-2 text-sm text-muted">
                The exact title on {titleUse.count} of {s.relevant} postings ({pct(titleUse.share)})
              </p>
            )}
          </Card>
          <Card className="p-5">
            <p className="text-xs font-medium tracking-wide text-muted uppercase">Salary band</p>
            {rec.salary_band ? (
              <>
                <p className="tabular mt-2 font-serif text-2xl leading-tight">
                  {money(rec.salary_band.low, rec.salary_band.currency)} to{" "}
                  {money(rec.salary_band.high, rec.salary_band.currency).replace(`${rec.salary_band.currency} `, "")}
                </p>
                <p className="mt-2 flex items-center gap-2 text-sm text-muted">
                  <ConfidenceBadge level={rec.salary_band.confidence} />
                  {rec.salary_band.postings} postings
                </p>
              </>
            ) : (
              <p className="mt-2 text-sm text-muted">Not enough disclosed pay to recommend one.</p>
            )}
          </Card>
          <Card className="p-5">
            <p className="text-xs font-medium tracking-wide text-muted uppercase">Lead with</p>
            <div className="mt-3 flex flex-wrap gap-1.5">
              {rec.lead_skills.length ? (
                rec.lead_skills.map((skill) => (
                  <span key={skill} className="rounded-full border border-line px-2.5 py-0.5 text-sm">
                    {skill}
                  </span>
                ))
              ) : (
                <span className="text-sm text-muted">No skills found.</span>
              )}
            </div>
          </Card>
        </div>
      </Section>

      {pay.median != null && (
        <Section title="Pay">
          <SalaryRange pay={pay} />
        </Section>
      )}

      {(s.skills.length > 0 || s.top_employers.length > 0) && (
        <Section title="Skills and employers">
          <div className="grid gap-4 md:grid-cols-2">
            {s.skills.length > 0 && (
              <Card className="p-6">
                <h3 className="mb-4 font-medium">Most requested skills</h3>
                <Bars
                  items={s.skills.slice(0, 10)}
                  denominator={`${s.analysed} postings read (${s.skills_named} name a specific skill)`}
                />
              </Card>
            )}
            {s.top_employers.length > 0 && (
              <Card className="p-6">
                <h3 className="mb-4 font-medium">Top hiring employers</h3>
                <Bars items={s.top_employers.slice(0, 10)} denominator={`${s.relevant} relevant postings`} />
              </Card>
            )}
          </div>
        </Section>
      )}

      <Section title="How this brief was made">
        <div className="border-t border-line/70">
          <Disclosure title={`Questions asked (${notes.questions_and_answers.length})`}>
            {notes.questions_and_answers.length ? (
              <ul className="space-y-1">
                {notes.questions_and_answers.map((qa) => (
                  <li key={qa.question}>
                    {qa.question} <span className="text-accent">→ {qa.answer}</span>
                  </li>
                ))}
              </ul>
            ) : (
              "None: the request was clear."
            )}
          </Disclosure>
          {notes.assumptions.length > 0 && (
            <Disclosure title={`Assumptions (${notes.assumptions.length})`}>
              <ul className="list-disc space-y-1 pl-5">
                {notes.assumptions.map((a) => (
                  <li key={a}>{a}</li>
                ))}
              </ul>
            </Disclosure>
          )}
          <Disclosure title={`Searches (${notes.searches.length}) and data notes`}>
            <p className="mb-2 text-muted">
              {notes.postings_fetched} fetched, {notes.postings_relevant} relevant,{" "}
              {notes.postings_analysed} read for skills; {notes.broadened_searches} broadened searches.
            </p>
            <ul className="list-disc space-y-1 pl-5">
              {[...notes.searches, ...notes.notes].map((line, i) => (
                <li key={i}>{line}</li>
              ))}
            </ul>
          </Disclosure>
          {brief.sources.length > 0 && (
            <Disclosure title={`Source postings (${brief.sources.length})`}>
              <ul className="space-y-1.5">
                {brief.sources.slice(0, allSources ? undefined : 12).map((p) => (
                  <li key={p.id} className="flex flex-wrap gap-x-2">
                    {p.url ? (
                      <a href={p.url} target="_blank" rel="noreferrer" className="text-accent underline-offset-2 hover:underline">
                        {p.title}
                      </a>
                    ) : (
                      p.title
                    )}
                    <span className="text-muted">
                      {[p.company, p.location, p.posted].filter(Boolean).join(" · ")}
                    </span>
                  </li>
                ))}
              </ul>
              {brief.sources.length > 12 && (
                <button
                  type="button"
                  className="mt-3 cursor-pointer text-sm font-medium text-accent"
                  onClick={() => setAllSources(!allSources)}
                >
                  {allSources ? "Show fewer" : `Show all ${brief.sources.length}`}
                </button>
              )}
            </Disclosure>
          )}
        </div>
      </Section>

      <motion.div variants={section} className="mt-12 flex flex-wrap gap-3">
        <Button onClick={() => download(`${file}.json`, JSON.stringify(brief, null, 2), "application/json")}>
          Download JSON
        </Button>
        <Button variant="secondary" onClick={() => download(`${file}.md`, markdown, "text/markdown")}>
          Download Markdown
        </Button>
        <Button variant="ghost" onClick={onNewSearch}>
          New search
        </Button>
      </motion.div>
    </motion.article>
  );
}
