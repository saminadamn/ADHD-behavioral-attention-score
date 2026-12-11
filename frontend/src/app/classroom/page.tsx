"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { ClassroomView, StudentView } from "@/lib/types";
import { cn, labelBg, tierColor, formatBas } from "@/lib/utils";

const CLASS_ID = "demo";

const SAMPLES = [
  { label: "On task",  prompt: "What is photosynthesis?", response: "Plants use sunlight, water and CO₂ to make glucose. It happens in the chloroplasts.", latency: 7.2 },
  { label: "Drifting", prompt: "Can you give an example of a metaphor?", response: "So a metaphor is like... sorry, someone's phone keeps buzzing, I can't think.", latency: 18.0 },
  { label: "Rushed",   prompt: "What is the speed of light, and why does it matter for how we see distant stars?", response: "Fast!", latency: 0.7 },
];

/** Inline BAS trajectory. Fixed 0–100 domain so every student is comparable. */
function Sparkline({ history, color }: { history: number[]; color: string }) {
  if (history.length < 2) {
    return <div className="h-[34px] flex items-center text-[11px] text-text-subtle">not enough turns</div>;
  }
  const W = 150, H = 34, P = 2;
  const pts = history.map((v, i) => {
    const x = P + (i / (history.length - 1)) * (W - 2 * P);
    const y = H - P - (v / 100) * (H - 2 * P);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  return (
    <svg width={W} height={H} className="overflow-visible" aria-hidden="true">
      {[25, 50, 75].map((g) => (
        <line key={g} x1={P} x2={W - P} y1={H - P - (g / 100) * (H - 2 * P)} y2={H - P - (g / 100) * (H - 2 * P)}
              stroke="#E7E0F3" strokeWidth="1" strokeDasharray="2 3" />
      ))}
      <polyline points={pts.join(" ")} fill="none" stroke={color} strokeWidth="2"
                strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={pts[pts.length - 1].split(",")[0]} cy={pts[pts.length - 1].split(",")[1]} r="2.8" fill={color} />
    </svg>
  );
}

function TierBadge({ tier }: { tier: string }) {
  if (tier === "PENDING") {
    return <span className="badge border-border text-text-subtle bg-surface-2">AWAITING FIRST TURN</span>;
  }
  const c = tierColor(tier);
  return (
    <span className="badge" style={{ color: c, borderColor: `${c}40`, backgroundColor: `${c}14` }}>
      {tier}
    </span>
  );
}

function StudentCard({ s, selected, onSelect }: {
  s: StudentView; selected: boolean; onSelect: () => void;
}) {
  const c = s.tier === "PENDING" ? "#9D90AC" : tierColor(s.tier);
  const urgent = s.tier === "BREAK" || s.tier === "SIMPLIFY";
  return (
    <button
      onClick={onSelect}
      className={cn(
        "card card-body text-left w-full transition-all hover:shadow-card-hover",
        selected ? "ring-2 ring-accent border-accent" : "",
      )}
      style={urgent ? { borderLeftWidth: "3px", borderLeftColor: c } : undefined}
    >
      <div className="flex items-start justify-between gap-3 mb-3">
        <div className="min-w-0">
          <div className="font-semibold text-text truncate">{s.name}</div>
          <div className="text-[11px] text-text-subtle mt-0.5">
            {s.turns} {s.turns === 1 ? "turn" : "turns"}
            {s.simulated && <span className="ml-1.5 text-accent">· simulated history</span>}
          </div>
        </div>
        <div className="text-right flex-shrink-0">
          <div className="text-2xl font-bold font-mono leading-none" style={{ color: c }}>
            {s.turns ? formatBas(s.current_bas) : "—"}
          </div>
          <div className="label mt-1">BAS</div>
        </div>
      </div>

      <Sparkline history={s.bas_history} color={c} />

      <div className="flex items-center gap-2 mt-3 flex-wrap">
        <TierBadge tier={s.tier} />
        {s.last_state && (
          <span className={cn("badge border", labelBg(s.last_state))}>{s.last_state}</span>
        )}
        {s.turns > 1 && (
          <span className="text-[11px] text-text-subtle font-mono ml-auto">IIV {s.iiv.toFixed(2)}</span>
        )}
      </div>
    </button>
  );
}

export default function ClassroomPage() {
  const [view, setView]       = useState<ClassroomView | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy]       = useState(false);
  const [error, setError]     = useState<string | null>(null);

  const [prompt, setPrompt]     = useState(SAMPLES[0].prompt);
  const [response, setResponse] = useState(SAMPLES[0].response);
  const [latency, setLatency]   = useState(SAMPLES[0].latency);
  const [newName, setNewName]   = useState("");

  const load = useCallback(async () => {
    try {
      setView(await api.classroom.get(CLASS_ID));
      setError(null);
    } catch {
      setView(null); // 404 until the class is seeded — not an error worth showing
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  async function run(fn: () => Promise<ClassroomView>) {
    setBusy(true); setError(null);
    try { setView(await fn()); }
    catch (e: unknown) { setError(e instanceof Error ? e.message : "API unavailable"); }
    finally { setBusy(false); }
  }

  const student = view?.students.find((s) => s.id === selected) ?? null;

  return (
    <div className="max-w-wide mx-auto px-6 pt-12 pb-20">

      <div className="mb-8 pb-8 border-b border-border">
        <p className="label mb-3">Teacher View</p>
        <h1 className="page-title mb-2">Classroom Roster</h1>
        <p className="text-sm text-text-muted max-w-prose">
          Every other page scores one turn at a time. A teacher has forty students, and the
          question during a lesson is which child has lost the thread <em>now</em>. This view
          keeps one attention trajectory per student and sorts the class by who needs attention
          most — the first card is where to look.
        </p>
      </div>

      {error && (
        <div className="card card-body mb-6 border-impulsive/30 bg-impulsive/5 text-sm text-impulsive">
          {error}
        </div>
      )}

      {loading ? (
        <p className="text-sm text-text-muted">Loading roster…</p>
      ) : !view ? (
        <div className="card card-body text-center py-14">
          <h2 className="section-title mb-2">No class in session</h2>
          <p className="text-sm text-text-muted mb-6 max-w-md mx-auto">
            Load a demonstration class of eight students with scripted attention histories,
            or start empty and add students yourself.
          </p>
          <div className="flex items-center justify-center gap-3">
            <button className="btn-primary" disabled={busy}
                    onClick={() => run(() => api.classroom.seed(CLASS_ID))}>
              {busy ? "Loading…" : "Load demonstration class"}
            </button>
            <button className="btn" disabled={busy}
                    onClick={() => run(() => api.classroom.addStudent(CLASS_ID, "Student 1"))}>
              Start empty
            </button>
          </div>
        </div>
      ) : (
        <>
          {/* Class summary */}
          <div className="flex flex-wrap items-center gap-8 mb-6">
            <div className="metric">
              <div className="label mb-0.5">Students</div>
              <div className="text-xl font-bold font-mono text-text">{view.n_students}</div>
            </div>
            <div className="metric" style={{ borderColor: view.n_needing_attention ? "#B4534D" : undefined }}>
              <div className="label mb-0.5">Need attention</div>
              <div className="text-xl font-bold font-mono"
                   style={{ color: view.n_needing_attention ? "#B4534D" : undefined }}>
                {view.n_needing_attention}
              </div>
            </div>
            <div className="metric">
              <div className="label mb-0.5">Class mean BAS</div>
              <div className="text-xl font-bold font-mono text-text">{formatBas(view.class_mean_bas)}</div>
            </div>
            <div className="ml-auto flex items-center gap-2">
              <button className="btn" disabled={busy} onClick={() => run(async () => {
                await api.classroom.reset(CLASS_ID); setSelected(null);
                return api.classroom.seed(CLASS_ID);
              })}>Reset class</button>
            </div>
          </div>

          {view.any_simulated && (
            <p className="text-[12px] text-text-muted border-l-2 border-accent pl-3 mb-6">
              Students marked <span className="text-accent">simulated history</span> were generated
              from scripted attention sequences, not from real children. Turns submitted below run
              through the live pipeline and are not simulated.
            </p>
          )}

          <div className="grid grid-cols-1 lg:grid-cols-[1fr_340px] gap-8 items-start">

            {/* Roster */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {view.students.map((s) => (
                <StudentCard key={s.id} s={s} selected={s.id === selected}
                             onSelect={() => setSelected(s.id === selected ? null : s.id)} />
              ))}
            </div>

            {/* Side panel */}
            <aside className="space-y-5 lg:sticky lg:top-[68px]">
              {student ? (
                <div className="card card-body">
                  <div className="label mb-1">Selected</div>
                  <h3 className="section-title mb-3">{student.name}</h3>

                  {student.turns > 0 && (
                    <>
                      <div className="flex items-center gap-4 text-sm mb-4">
                        <span className="font-mono font-bold text-lg"
                              style={{ color: tierColor(student.tier) }}>
                          {formatBas(student.current_bas)}
                        </span>
                        <TierBadge tier={student.tier} />
                      </div>
                      <div className="grid grid-cols-3 gap-2 text-center mb-4">
                        {([["Focused", student.n_focused], ["Distracted", student.n_distracted],
                           ["Impulsive", student.n_impulsive]] as const).map(([k, n]) => (
                          <div key={k} className="bg-surface-2 rounded-md py-2">
                            <div className="font-mono font-bold text-text">{n}</div>
                            <div className="text-[10px] text-text-subtle">{k}</div>
                          </div>
                        ))}
                      </div>
                      {student.last_intervention && (
                        <div className="border-t border-border pt-3">
                          <div className="label mb-1.5">Suggested now</div>
                          <p className="text-sm text-text mb-2">{student.last_intervention}</p>
                          <p className="text-[12px] text-text-muted">{student.last_rationale}</p>
                        </div>
                      )}
                    </>
                  )}

                  {/* Submit a real turn */}
                  <div className="border-t border-border pt-4 mt-4 space-y-3">
                    <div className="label">Record a turn</div>
                    <div className="flex gap-1.5 flex-wrap">
                      {SAMPLES.map((s) => (
                        <button key={s.label} className="badge border-border text-text-muted hover:text-text"
                                onClick={() => { setPrompt(s.prompt); setResponse(s.response); setLatency(s.latency); }}>
                          {s.label}
                        </button>
                      ))}
                    </div>
                    <textarea className="input font-mono text-[12px]" rows={2} value={prompt}
                              onChange={(e) => setPrompt(e.target.value)} placeholder="Teacher prompt" />
                    <textarea className="input font-mono text-[12px]" rows={3} value={response}
                              onChange={(e) => setResponse(e.target.value)} placeholder="Student response" />
                    <label className="block">
                      <span className="label">Response latency — {latency.toFixed(1)}s</span>
                      <input type="range" min={0.3} max={30} step={0.1} value={latency}
                             className="w-full accent-accent mt-1.5"
                             onChange={(e) => setLatency(parseFloat(e.target.value))} />
                    </label>
                    <button className="btn-primary w-full justify-center" disabled={busy || !prompt.trim() || !response.trim()}
                            onClick={() => run(() => api.classroom.submitTurn(CLASS_ID, {
                              student_id: student.id, teacher_prompt: prompt,
                              student_response: response, response_latency: latency,
                            }))}>
                      {busy ? "Scoring…" : `Score turn for ${student.name.split(" ")[0]}`}
                    </button>
                  </div>
                </div>
              ) : (
                <div className="card card-body text-sm text-text-muted">
                  Select a student to see their support suggestion and record a turn.
                </div>
              )}

              <div className="card card-body">
                <div className="label mb-2">Add a student</div>
                <div className="flex gap-2">
                  <input className="input" value={newName} placeholder="Name"
                         onChange={(e) => setNewName(e.target.value)} />
                  <button className="btn flex-shrink-0" disabled={busy || !newName.trim()}
                          onClick={() => run(async () => {
                            const v = await api.classroom.addStudent(CLASS_ID, newName.trim());
                            setNewName(""); return v;
                          })}>Add</button>
                </div>
              </div>

              <p className="text-[11px] text-text-subtle leading-relaxed">
                Roster state is held in the server&apos;s memory and is cleared when the instance
                restarts or sleeps. Keeping a child&apos;s attention record across weeks needs a
                datastore and a consent model — that is pilot work, not demonstration work.
              </p>
            </aside>
          </div>
        </>
      )}
    </div>
  );
}
