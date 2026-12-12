import { AnimatePresence, motion } from "motion/react";
import { useEffect, useState, type FormEvent } from "react";
import { accessCode, health, setAccessCode } from "../lib/api";
import type { HiringRequest } from "../lib/types";
import { Loader } from "./Loader";
import { Aside, Button, Chip, EASE_OUT, FIELD, Label, SPRING, rise } from "./ui";

const EXAMPLES = [
  { role: "Data Analyst", location: "Bangalore" },
  { role: "Engineer", location: "Texas" },
  { role: "Registered Nurse", location: "Ohio" },
];

interface Props {
  onStart: (request: HiringRequest, reviewPlan: boolean) => Promise<void>;
}

export function RequestForm({ onStart }: Props) {
  const [role, setRole] = useState("");
  const [location, setLocation] = useState("");
  const [more, setMore] = useState(false);
  const [seniority, setSeniority] = useState("");
  const [workMode, setWorkMode] = useState("");
  const [currency, setCurrency] = useState("");
  const [reviewPlan, setReviewPlan] = useState(false);
  const [needsCode, setNeedsCode] = useState(false);
  const [code, setCode] = useState(accessCode());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    health()
      .then((h) => setNeedsCode(h.access_code_required))
      .catch(() => setError("The server is not reachable. Is the API running?"));
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!role.trim() || !location.trim()) return;
    setBusy(true);
    setError("");
    if (needsCode) setAccessCode(code.trim());
    try {
      await onStart(
        {
          role: role.trim(),
          location: location.trim(),
          seniority: seniority || null,
          work_mode: workMode || null,
          currency: currency.trim() || null,
        },
        reviewPlan,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start the run.");
      setBusy(false);
    }
  }

  return (
    <motion.section
      key="form"
      className="mx-auto w-full max-w-2xl px-5 pt-12 pb-20 sm:pt-20"
      exit={{ opacity: 0, transition: { duration: 0.2 } }}
    >
      <motion.div {...rise}>
        <Aside className="mb-3 -rotate-2">a market brief in about a minute</Aside>
        <h1 className="font-serif text-5xl leading-[1.02] tracking-tight sm:text-7xl">
          Who are you <em className="text-accent">hiring</em> for?
        </h1>
        <p className="mt-5 max-w-lg text-[17px] leading-relaxed text-muted">
          Scout reads live job postings for the role and place, asks when something is unclear,
          and writes a brief you can hand to a client: demand, pay, skills and how hard the hire
          will be.
        </p>
      </motion.div>

      <motion.form
        layoutId="request-card"
        transition={SPRING}
        onSubmit={submit}
        className="relative mt-10 rounded-2xl border border-line/80 bg-card p-6 shadow-[0_1px_2px_rgb(31_26_23/0.04),0_16px_40px_-24px_rgb(31_26_23/0.25)] sm:p-8"
      >
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ delay: 0.15, duration: 0.4 }}
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <Label htmlFor="role">Role</Label>
              <input
                id="role"
                className={FIELD}
                placeholder="e.g. Data Analyst"
                value={role}
                onChange={(e) => setRole(e.target.value)}
                maxLength={120}
                required
                autoFocus
              />
            </div>
            <div>
              <Label htmlFor="location">Location</Label>
              <input
                id="location"
                className={FIELD}
                placeholder="e.g. Bangalore"
                value={location}
                onChange={(e) => setLocation(e.target.value)}
                maxLength={120}
                required
              />
            </div>
          </div>

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <span className="mr-1 text-xs text-muted">Try</span>
            {EXAMPLES.map((example) => (
              <Chip
                key={example.role}
                onClick={() => {
                  setRole(example.role);
                  setLocation(example.location);
                }}
              >
                {example.role} · {example.location}
              </Chip>
            ))}
          </div>

          <button
            type="button"
            onClick={() => setMore(!more)}
            aria-expanded={more}
            className="mt-6 flex cursor-pointer items-center gap-2 text-sm font-medium text-ink hover:text-accent"
          >
            <motion.span animate={{ rotate: more ? 90 : 0 }} transition={SPRING} aria-hidden>
              ›
            </motion.span>
            Optional details
          </button>
          <AnimatePresence initial={false}>
            {more && (
              <motion.div
                initial={{ height: 0, opacity: 0 }}
                animate={{ height: "auto", opacity: 1 }}
                exit={{ height: 0, opacity: 0 }}
                transition={{ duration: 0.35, ease: EASE_OUT }}
                className="overflow-hidden"
              >
                <div className="grid gap-4 pt-4 sm:grid-cols-3">
                  <div>
                    <Label htmlFor="seniority">Seniority</Label>
                    <select
                      id="seniority"
                      className={FIELD}
                      value={seniority}
                      onChange={(e) => setSeniority(e.target.value)}
                    >
                      <option value="">Any</option>
                      {["intern", "junior", "mid", "senior", "lead", "executive"].map((s) => (
                        <option key={s} value={s}>
                          {s[0].toUpperCase() + s.slice(1)}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <Label htmlFor="work-mode">Work mode</Label>
                    <select
                      id="work-mode"
                      className={FIELD}
                      value={workMode}
                      onChange={(e) => setWorkMode(e.target.value)}
                    >
                      <option value="">Any</option>
                      <option value="onsite">On-site</option>
                      <option value="hybrid">Hybrid</option>
                      <option value="remote">Remote</option>
                    </select>
                  </div>
                  <div>
                    <Label htmlFor="currency">Pay currency</Label>
                    <input
                      id="currency"
                      className={`${FIELD} uppercase`}
                      placeholder="Local"
                      value={currency}
                      onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                      maxLength={3}
                      pattern="[A-Za-z]{3}"
                      title="Three-letter code, e.g. USD"
                    />
                  </div>
                </div>
              </motion.div>
            )}
          </AnimatePresence>

          <div className="mt-6 flex items-center justify-between gap-4 border-t border-line/60 pt-6">
            <label className="flex cursor-pointer items-center gap-3 text-sm text-ink select-none">
              <button
                type="button"
                role="switch"
                aria-checked={reviewPlan}
                onClick={() => setReviewPlan(!reviewPlan)}
                className={`relative h-6 w-11 shrink-0 cursor-pointer rounded-full border transition-colors ${
                  reviewPlan ? "border-accent bg-accent" : "border-field bg-paper"
                }`}
              >
                <motion.span
                  layout
                  transition={SPRING}
                  className={`absolute top-0.5 h-4.5 w-4.5 rounded-full shadow ${
                    reviewPlan ? "right-0.5 bg-card" : "left-0.5 bg-muted"
                  }`}
                />
              </button>
              Let me approve the search plan first
            </label>
          </div>

          {needsCode && (
            <div className="mt-5">
              <Label htmlFor="code">Access code</Label>
              <input
                id="code"
                className={FIELD}
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="Ask the owner of this demo"
                required
              />
            </div>
          )}

          <AnimatePresence>
            {error && (
              <motion.p
                role="alert"
                {...rise}
                exit={{ opacity: 0 }}
                className="mt-5 rounded-xl bg-accent-soft px-4 py-3 text-sm text-accent"
              >
                {error}
              </motion.p>
            )}
          </AnimatePresence>

          <Button type="submit" disabled={busy} className="mt-6 w-full py-3.5 text-base">
            {busy ? <Loader size={16} className="text-card" label="Starting" /> : null}
            {busy ? "Starting…" : "Scout the market"}
            {!busy && <span aria-hidden>→</span>}
          </Button>
        </motion.div>
      </motion.form>

      <motion.p
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        transition={{ delay: 0.5 }}
        className="mt-6 text-center text-xs text-muted"
      >
        Live postings from Adzuna. Every figure is computed from the postings, never invented.
      </motion.p>
    </motion.section>
  );
}
