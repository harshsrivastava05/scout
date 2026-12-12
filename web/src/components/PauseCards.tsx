import { motion } from "motion/react";
import { useState, type FormEvent, type ReactNode } from "react";
import { MARKETS } from "../lib/format";
import type { Question, SearchPlan } from "../lib/types";
import { Loader } from "./Loader";
import { Aside, Button, Chip, EASE_OUT, FIELD, Label, TraceBorder } from "./ui";

type Reply = Record<string, unknown>;

function PauseCard({ aside, children }: { aside: string; children: ReactNode }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 12, scale: 0.98 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0, y: -8, transition: { duration: 0.2 } }}
      transition={{ duration: 0.5, ease: EASE_OUT }}
      className="relative mt-4 rounded-2xl bg-card p-5 shadow-[0_16px_40px_-24px_rgb(31_26_23/0.3)] sm:p-6"
    >
      <TraceBorder />
      <Aside className="mb-4 -rotate-1">{aside}</Aside>
      {children}
    </motion.div>
  );
}

export function ClarifyCard({
  questions,
  busy,
  onReply,
}: {
  questions: Question[];
  busy: boolean;
  onReply: (reply: Reply) => void;
}) {
  const [answers, setAnswers] = useState(() => questions.map(() => ""));
  const set = (i: number, value: string) =>
    setAnswers((current) => current.map((a, j) => (j === i ? value : a)));

  function submit(event: FormEvent) {
    event.preventDefault();
    onReply({ answers: answers.map((a) => a.trim()) });
  }

  return (
    <PauseCard aside={questions.length > 1 ? "a few quick questions first" : "one quick question first"}>
      <form onSubmit={submit} className="space-y-6">
        {questions.map((q, i) => (
          <fieldset key={q.question}>
            <legend className="font-serif text-xl leading-snug">{q.question}</legend>
            <div className="mt-3 flex flex-wrap gap-2">
              {q.options.map((option) => (
                <Chip key={option} selected={answers[i] === option} onClick={() => set(i, option)}>
                  {option}
                </Chip>
              ))}
            </div>
            <input
              aria-label={`Your own answer to: ${q.question}`}
              className={`${FIELD} mt-3 py-2.5 text-sm`}
              placeholder="Or answer in your own words"
              value={q.options.includes(answers[i]) ? "" : answers[i]}
              onChange={(e) => set(i, e.target.value)}
              maxLength={300}
            />
          </fieldset>
        ))}
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" disabled={busy}>
            {busy && <Loader size={14} className="text-card" label="Sending" />}
            Continue
          </Button>
          <Button
            type="button"
            variant="ghost"
            disabled={busy}
            onClick={() => onReply({ answers: [] })}
          >
            Skip: use your best judgement
          </Button>
        </div>
      </form>
    </PauseCard>
  );
}

export function PlanReviewCard({
  plan,
  busy,
  onReply,
}: {
  plan: SearchPlan;
  busy: boolean;
  onReply: (reply: Reply) => void;
}) {
  const [draft, setDraft] = useState(plan);
  const [newTitle, setNewTitle] = useState("");
  const edited = JSON.stringify(draft) !== JSON.stringify(plan);

  function addTitle() {
    const title = newTitle.trim();
    if (title && !draft.title_variants.includes(title) && draft.title_variants.length < 4) {
      setDraft({ ...draft, title_variants: [...draft.title_variants, title] });
    }
    setNewTitle("");
  }

  return (
    <PauseCard aside="here's my plan. look right?">
      <div className="space-y-5">
        <div>
          <Label htmlFor="titles">Job titles to search</Label>
          <div id="titles" className="flex flex-wrap gap-2">
            {draft.title_variants.map((title) => (
              <span
                key={title}
                className="inline-flex items-center gap-1.5 rounded-full border border-line bg-card py-1 pr-1.5 pl-3 text-sm"
              >
                {title}
                <button
                  type="button"
                  aria-label={`Remove ${title}`}
                  disabled={draft.title_variants.length === 1}
                  onClick={() =>
                    setDraft({ ...draft, title_variants: draft.title_variants.filter((t) => t !== title) })
                  }
                  className="grid h-5 w-5 cursor-pointer place-items-center rounded-full text-muted hover:bg-accent-soft hover:text-accent disabled:opacity-30"
                >
                  ×
                </button>
              </span>
            ))}
            {draft.title_variants.length < 4 && (
              <input
                aria-label="Add a job title"
                className="w-40 rounded-full border border-dashed border-field bg-transparent px-3 py-1 text-sm outline-none focus:border-accent"
                placeholder="+ add a title"
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    addTitle();
                  }
                }}
                onBlur={addTitle}
              />
            )}
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <Label htmlFor="where">Where</Label>
            <input
              id="where"
              className={`${FIELD} py-2.5 text-sm`}
              value={draft.where}
              placeholder="Whole country"
              onChange={(e) => setDraft({ ...draft, where: e.target.value })}
            />
          </div>
          <div>
            <Label htmlFor="market">Market</Label>
            <p id="market" className="py-2.5 text-sm text-ink">
              {MARKETS[draft.country] ?? draft.country}
            </p>
          </div>
        </div>

        <Range
          id="days"
          label="Posted within"
          suffix="days"
          min={1}
          max={90}
          value={draft.max_days_old}
          onChange={(v) => setDraft({ ...draft, max_days_old: v })}
        />
        <Range
          id="target"
          label="Aim for"
          suffix="postings"
          min={20}
          max={250}
          step={10}
          value={draft.target_postings}
          onChange={(v) => setDraft({ ...draft, target_postings: v })}
        />

        <div className="flex flex-wrap items-center gap-3 pt-1">
          <Button disabled={busy} onClick={() => onReply({ plan: edited ? draft : null })}>
            {busy && <Loader size={14} className="text-card" label="Sending" />}
            {edited ? "Search with my changes" : "Approve and search"}
          </Button>
          {edited && (
            <Button variant="ghost" disabled={busy} onClick={() => setDraft(plan)}>
              Undo changes
            </Button>
          )}
        </div>
      </div>
    </PauseCard>
  );
}

function Range(props: {
  id: string;
  label: string;
  suffix: string;
  min: number;
  max: number;
  step?: number;
  value: number;
  onChange: (value: number) => void;
}) {
  return (
    <div>
      <div className="flex items-baseline justify-between">
        <Label htmlFor={props.id}>{props.label}</Label>
        <span className="tabular text-sm text-ink">
          {props.value} {props.suffix}
        </span>
      </div>
      <input
        id={props.id}
        type="range"
        min={props.min}
        max={props.max}
        step={props.step ?? 1}
        value={props.value}
        onChange={(e) => props.onChange(Number(e.target.value))}
        className="w-full cursor-pointer accent-accent"
      />
    </div>
  );
}
