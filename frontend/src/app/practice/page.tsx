"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type {
  Band, PracticeQuestion, PracticeAnswer, PracticeOption, SweepResponse,
} from "@/lib/types";
import { cn, labelBg, labelColor, tierColor, formatPct } from "@/lib/utils";

/** One feature as a bar, with the classifier's threshold marked on it. */
function Bar({ label, hint, value, threshold, rule, crossed }: {
  label: string; hint: string; value: number;
  threshold: number | null; rule: string | null; crossed: boolean;
}) {
  // Sentiment is the only −1..1 feature; map it onto the same 0..1 track.
  const isSigned = label === "Sentiment";
  const pos = isSigned ? (value + 1) / 2 : Math.max(0, Math.min(1, value));
  const color = crossed ? "#B4534D" : "#8B5CF6";
  return (
    <div className="py-2">
      <div className="flex items-baseline justify-between gap-3 mb-1.5">
        <span className={cn("text-sm", crossed ? "font-semibold text-impulsive" : "text-text")}>
          {label}
        </span>
        <span className="font-mono text-sm tabular-nums" style={{ color }}>
          {value.toFixed(isSigned ? 2 : 3)}
        </span>
      </div>
      <div className="relative h-2 rounded-full bg-surface-2 overflow-visible">
        <div className="absolute inset-y-0 left-0 rounded-full transition-all duration-500"
             style={{ width: `${pos * 100}%`, backgroundColor: color }} />
        {threshold !== null && (
          <div className="absolute -top-1 -bottom-1 w-px bg-text-subtle"
               style={{ left: `${threshold * 100}%` }} title={`threshold ${threshold}`} />
        )}
      </div>
      <div className="flex items-baseline justify-between gap-3 mt-1">
        <span className="text-[11px] text-text-subtle">{hint}</span>
        {rule && (
          <span className={cn("text-[11px] font-mono whitespace-nowrap",
                              crossed ? "text-impulsive font-semibold" : "text-text-subtle")}>
            {threshold} {rule}
          </span>
        )}
      </div>
    </div>
  );
}


/**
 * Describe what the sweep actually did. Derived from the returned numbers
 * rather than written in advance, because the direction of drift depends on
 * the answer: a short reply loses completeness when a filler displaces its
 * final punctuation, while a long one gains engagement from the extra words.
 */
function describeSweep(sweep: SweepResponse): string {
  const steps = sweep.steps;
  if (steps.length < 2) return "Not enough steps to compare.";
  const first = steps[0], last = steps[steps.length - 1];
  const changedAt = steps.find((s) => s.attention_state !== first.attention_state);

  const move = (a: number, b: number, name: string) => {
    const d = b - a;
    if (Math.abs(d) < 0.005) return `${name} did not move`;
    return `${name} ${d > 0 ? "rose" : "fell"} from ${a.toFixed(3)} to ${b.toFixed(3)}`;
  };

  const label = changedAt
    ? `the label changes from ${first.attention_state} to ${changedAt.attention_state} at ${changedAt.n_fillers} filler${changedAt.n_fillers === 1 ? "" : "s"}`
    : `the label never changes — it stays ${first.attention_state} throughout`;

  return `${label}. Across the sweep, ` +
    `${move(first.engagement_score, last.engagement_score, "engagement")} and ` +
    `${move(first.completeness_score, last.completeness_score, "completeness")}. ` +
    `No feature looks for disfluency, so any movement here is a side effect of ` +
    `extra words and shifted punctuation, not the model recognising hesitation.`;
}

export default function PracticePage() {
  const [bands, setBands]       = useState<Band[]>([]);
  const [band, setBand]         = useState("middle");
  const [question, setQuestion] = useState<PracticeQuestion | null>(null);
  const [picked, setPicked]     = useState<PracticeOption | null>(null);
  const [answer, setAnswer]     = useState<PracticeAnswer | null>(null);
  const [sweep, setSweep]       = useState<SweepResponse | null>(null);
  const [busy, setBusy]         = useState(false);
  const [error, setError]       = useState<string | null>(null);

  useEffect(() => {
    api.practice.bands().then((b) => setBands(b.bands)).catch(() => {});
  }, []);

  const generate = useCallback(async (b: string) => {
    setBusy(true); setError(null); setPicked(null); setAnswer(null); setSweep(null);
    try { setQuestion(await api.practice.question(b, question?.prompt)); }
    catch (e: unknown) { setError(e instanceof Error ? e.message : "API unavailable"); }
    finally { setBusy(false); }
  }, [question?.prompt]);

  async function choose(o: PracticeOption) {
    if (!question) return;
    setBusy(true); setError(null); setPicked(o); setAnswer(null); setSweep(null);
    try {
      setAnswer(await api.practice.answer({
        teacher_prompt: question.prompt,
        student_response: o.text,
        response_latency: o.latency,
      }));
    } catch (e: unknown) { setError(e instanceof Error ? e.message : "API unavailable"); }
    finally { setBusy(false); }
  }

  async function runSweep() {
    if (!question || !picked) return;
    setBusy(true);
    try {
      setSweep(await api.practice.sweep({
        teacher_prompt: question.prompt,
        student_response: picked.text,
        response_latency: picked.latency,
      }));
    } catch (e: unknown) { setError(e instanceof Error ? e.message : "API unavailable"); }
    finally { setBusy(false); }
  }

  return (
    <div className="max-w-wide mx-auto px-6 pt-12 pb-20">

      <div className="mb-8 pb-8 border-b border-border">
        <p className="label mb-3">Guided Demo</p>
        <h1 className="page-title mb-2">Try It Yourself</h1>
        <p className="text-sm text-text-muted max-w-prose">
          Pick a school level, generate a question, then answer it as the student would.
          The reply goes through the live pipeline and the third panel shows every feature
          it measured and exactly which one crossed a threshold.
        </p>
      </div>

      {answer?.degraded && (
        <div className="card card-body mb-6 border-distracted/40 bg-distracted/5">
          <p className="text-sm font-semibold text-distracted mb-1">
            The embedding model is not loaded on this backend.
          </p>
          <p className="text-[13px] text-text-muted">
            Topic shift is falling back to word overlap, which scores a correct but
            reworded answer as a total topic change. Classifications on this page are
            not representative until the encoder loads.
          </p>
        </div>
      )}

      {error && (
        <div className="card card-body mb-6 border-impulsive/30 bg-impulsive/5 text-sm text-impulsive">
          {error}
        </div>
      )}

      {/* ── 1 · LEVEL ──────────────────────────────────────── */}
      <section className="mb-8">
        <div className="flex items-center gap-3 mb-4">
          <span className="w-6 h-6 shrink-0 self-center rounded-full bg-accent text-white text-xs font-bold inline-flex items-center justify-center leading-none">1</span>
          <h2 className="section-title">Choose a level</h2>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mb-4">
          {bands.map((b) => (
            <button key={b.key} onClick={() => { setBand(b.key); generate(b.key); }}
                    className={cn("card card-body text-left transition-all hover:shadow-card-hover",
                                  band === b.key ? "ring-2 ring-accent border-accent" : "")}>
              <div className="font-semibold text-text mb-0.5">{b.label}</div>
              <div className="text-[11px] text-text-subtle mb-2">{b.detail}</div>
              <div className="badge border-accent/25 bg-accent/10 text-accent">{b.bloom}</div>
              <p className="text-[11px] text-text-muted mt-2 leading-relaxed">{b.note}</p>
            </button>
          ))}
        </div>

        <button className="btn-primary" disabled={busy} onClick={() => generate(band)}>
          {busy && !question ? "Generating…" : question ? "Generate another question" : "Generate a question"}
        </button>

        <p className="text-[11px] text-text-subtle mt-3 border-l-2 border-border pl-3 max-w-prose">
          The level chooses which question is asked and at what Bloom level. It is a
          question-generation feature — nothing here claims the classifier behaves
          differently for different ages, because no data from real children exists.
        </p>
      </section>

      {/* ── 2 · ANSWER ─────────────────────────────────────── */}
      {question && (
        <section className="mb-8">
          <div className="flex items-center gap-3 mb-4">
            <span className="w-6 h-6 shrink-0 self-center rounded-full bg-accent text-white text-xs font-bold inline-flex items-center justify-center leading-none">2</span>
            <h2 className="section-title">Answer as the student</h2>
          </div>

          <div className="card card-body mb-4">
            <div className="flex items-center gap-2 mb-3 flex-wrap">
              <span className="badge border-border text-text-muted">{question.band_label}</span>
              <span className="badge border-border text-text-muted">{question.subject}</span>
              <span className="badge border-accent/25 bg-accent/10 text-accent">Bloom: {question.bloom}</span>
            </div>
            <p className="text-lg text-text leading-snug">{question.prompt}</p>
          </div>

          <div className="space-y-2.5">
            {question.options.map((o, i) => (
              <button key={i} onClick={() => choose(o)} disabled={busy}
                      className={cn("card card-body w-full text-left transition-all hover:shadow-card-hover",
                                    picked?.text === o.text ? "ring-2 ring-accent border-accent" : "")}>
                <div className="flex items-start gap-3">
                  <span className="font-mono text-xs text-text-subtle mt-0.5 flex-shrink-0">
                    {String.fromCharCode(65 + i)}
                  </span>
                  <span className="text-sm text-text flex-1">{o.text}</span>
                  <span className="font-mono text-[11px] text-text-subtle flex-shrink-0 mt-0.5">
                    {o.latency.toFixed(1)}s
                  </span>
                </div>
              </button>
            ))}
          </div>
          <p className="text-[11px] text-text-subtle mt-3">
            Each option carries its own response time, because timing is one of the inputs.
            Options are shuffled, so position gives nothing away.
          </p>
        </section>
      )}

      {/* ── 3 · WHY ────────────────────────────────────────── */}
      {answer && (
        <section className="mb-8">
          <div className="flex items-center gap-3 mb-4">
            <span className="w-6 h-6 shrink-0 self-center rounded-full bg-accent text-white text-xs font-bold inline-flex items-center justify-center leading-none">3</span>
            <h2 className="section-title">Why it decided that</h2>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-[1fr_330px] gap-6 items-start">
            <div className="card card-body">
              <div className="label mb-3">Every feature measured</div>
              {answer.bars.map(({ key, ...rest }) => <Bar key={key} {...rest} />)}
              <p className="text-[11px] text-text-subtle mt-3 pt-3 border-t border-border">
                The thin vertical line is the classifier&apos;s threshold. Bars in red crossed
                it — those are the features that decided the label. Sentiment is computed
                but the rules never read it.
              </p>
            </div>

            <aside className="space-y-4">
              <div className="card card-body text-center">
                <div className="label mb-2">Classified as</div>
                <div className="text-3xl font-bold mb-2" style={{ color: labelColor(answer.attention_state) }}>
                  {answer.attention_state}
                </div>
                <div className={cn("badge border inline-block", labelBg(answer.attention_state))}>
                  {formatPct(answer.confidence)} confidence
                </div>
                <div className="grid grid-cols-2 gap-2 mt-4 text-center">
                  <div className="bg-surface-2 rounded-md py-2">
                    <div className="font-mono font-bold text-text">
                      {answer.reward > 0 ? "+" : ""}{answer.reward}
                    </div>
                    <div className="text-[10px] text-text-subtle">reward</div>
                  </div>
                  <div className="bg-surface-2 rounded-md py-2">
                    <div className="font-mono font-bold" style={{ color: tierColor(answer.tier) }}>
                      {answer.tier}
                    </div>
                    <div className="text-[10px] text-text-subtle">tier</div>
                  </div>
                </div>
              </div>

              <div className="card card-body">
                <div className="label mb-2">What the teacher would see</div>
                <p className="text-sm text-text mb-2">{answer.intervention}</p>
                <p className="text-[12px] text-text-muted">{answer.rationale}</p>
              </div>
            </aside>
          </div>
        </section>
      )}

      {/* ── 4 · FILLER-WORD PROBE ──────────────────────────── */}
      {answer && (
        <section>
          <div className="flex items-center gap-3 mb-4">
            <span className="w-6 h-6 shrink-0 self-center rounded-full border border-border text-text-muted text-xs font-bold inline-flex items-center justify-center leading-none">4</span>
            <h2 className="section-title">Does it notice filler words?</h2>
          </div>

          {!sweep ? (
            <div className="card card-body">
              <p className="text-sm text-text-muted mb-4 max-w-prose">
                Take the answer you just chose, add &ldquo;um&rdquo;, &ldquo;uh&rdquo;,
                &ldquo;like&rdquo; one at a time, and re-score it at every step. Everything
                else is held constant, so whatever moves is the model reacting to
                disfluency alone.
              </p>
              <button className="btn" disabled={busy} onClick={runSweep}>
                {busy ? "Running…" : "Run the probe"}
              </button>
            </div>
          ) : (
            <div className="card card-body">
              <table className="data-table w-full text-sm">
                <thead>
                  <tr className="text-left">
                    <th className="label pb-2">Fillers</th>
                    <th className="label pb-2">Classified</th>
                    <th className="label pb-2 text-right">Engagement</th>
                    <th className="label pb-2 text-right">Completeness</th>
                    <th className="label pb-2 text-right">Repetition</th>
                  </tr>
                </thead>
                <tbody>
                  {sweep.steps.map((s) => (
                    <tr key={s.n_fillers} className="border-t border-border">
                      <td className="py-2 font-mono">{s.n_fillers}</td>
                      <td className="py-2">
                        <span className={cn("badge border", labelBg(s.attention_state))}>
                          {s.attention_state}
                        </span>
                      </td>
                      <td className="py-2 text-right font-mono tabular-nums">{s.engagement_score.toFixed(3)}</td>
                      <td className="py-2 text-right font-mono tabular-nums">{s.completeness_score.toFixed(3)}</td>
                      <td className="py-2 text-right font-mono tabular-nums">{s.repetition_score.toFixed(3)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>

              <div className="mt-4 pt-4 border-t border-border">
                <p className="text-sm text-text mb-2">
                  <strong>Finding:</strong> {describeSweep(sweep)}
                </p>
                <p className="text-[11px] text-text-subtle">{sweep.caveat}</p>
              </div>

              <details className="mt-3">
                <summary className="text-[12px] text-text-muted cursor-pointer">
                  Show the text at each step
                </summary>
                <div className="mt-2 space-y-1.5">
                  {sweep.steps.map((s) => (
                    <p key={s.n_fillers} className="text-[11px] font-mono text-text-muted">
                      <span className="text-text-subtle">{s.n_fillers}·</span> {s.text}
                    </p>
                  ))}
                </div>
              </details>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
