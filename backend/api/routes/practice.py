"""
Guided demonstration: generate a question for a school level, answer it as the
student, and see which feature decided the classification.

Scope note. The level bands choose *which question is asked* and at what
Bloom level. They are a product feature, not evidence: nothing here measures
real children, and no claim is made that the classifier behaves differently by
age. The only comparative result this module produces is the disfluency sweep,
which holds a response fixed and varies one thing, so it describes the model's
own sensitivity rather than any population.
"""
from __future__ import annotations

import random
import re

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/practice", tags=["practice"])


# ───────────────────────────────────────────────────────────── bands ──
BANDS: dict[str, dict] = {
    "primary": {
        "label": "Primary school",
        "detail": "Classes 1–5 · ages 6–10",
        "bloom": "Remember / Understand",
        "note": "Short recall questions, concrete vocabulary, one idea per question.",
    },
    "middle": {
        "label": "Middle school",
        "detail": "Classes 6–8 · ages 11–13",
        "bloom": "Understand / Apply",
        "note": "Explanation and worked application, two linked ideas per question.",
    },
    "senior": {
        "label": "High school & college",
        "detail": "Class 9 and above · ages 14+",
        "bloom": "Analyze / Evaluate",
        "note": "Multi-clause questions asking for comparison, cause, or judgement.",
    },
}

# Each option is written to exercise one branch of the classifier. `kind` is
# what the option is *meant* to show; the label the pipeline actually returns
# is computed live and may differ — that difference is the interesting part.
QUESTIONS: list[dict] = [
    # ── primary ──────────────────────────────────────────────────────
    {
        "band": "primary", "subject": "Science", "bloom": "Remember",
        "prompt": "What do plants need to grow?",
        "options": [
            {"kind": "on_task", "text": "Plants need sunlight, water and air to grow. They also need soil for food.", "latency": 6.5},
            {"kind": "drifting", "text": "My mother has plants at home. Yesterday we went to the market and I got a kite.", "latency": 16.0},
            {"kind": "rushed", "text": "Water!", "latency": 0.6},
            {"kind": "repetitive", "text": "Plants need water and water and sun and water and sun to grow up.", "latency": 5.2},
            {"kind": "incomplete", "text": "Plants need sunlight and water and also they need the", "latency": 8.0},
        ],
    },
    {
        "band": "primary", "subject": "Mathematics", "bloom": "Remember",
        "prompt": "What is six times seven?",
        "options": [
            {"kind": "on_task", "text": "Six times seven is forty-two.", "latency": 3.1},
            {"kind": "drifting", "text": "Um, is it nearly lunch time? I forgot my tiffin box today.", "latency": 14.0},
            {"kind": "rushed", "text": "42", "latency": 0.5},
            {"kind": "repetitive", "text": "Seven seven seven times six six is forty two forty two.", "latency": 4.4},
            {"kind": "incomplete", "text": "Six sevens are, let me think, six sevens are forty and", "latency": 9.5},
        ],
    },
    {
        "band": "primary", "subject": "English", "bloom": "Understand",
        "prompt": "What is a noun?",
        "options": [
            {"kind": "on_task", "text": "A noun is a naming word. It names a person, a place, an animal or a thing.", "latency": 7.0},
            {"kind": "drifting", "text": "A noun is a... sorry, someone is knocking on the door, I can't hear properly.", "latency": 17.5},
            {"kind": "rushed", "text": "name name name word", "latency": 0.8},
            {"kind": "repetitive", "text": "A noun is a name, a naming name, a name word, a naming word.", "latency": 5.0},
            {"kind": "incomplete", "text": "A noun is a word that names a person or a place or the", "latency": 8.4},
        ],
    },
    # ── middle ───────────────────────────────────────────────────────
    {
        "band": "middle", "subject": "Science", "bloom": "Understand",
        "prompt": "Explain what happens during photosynthesis.",
        "options": [
            {"kind": "on_task", "text": "Plants take in carbon dioxide and water, and use energy from sunlight to turn them into glucose and oxygen. It happens in the chloroplasts of the leaf.", "latency": 9.4},
            {"kind": "drifting", "text": "So photosynthesis is about leaves and... wait, is that a bird outside the window? Sorry, what was the question again?", "latency": 19.0},
            {"kind": "rushed", "text": "Plants make food from the sun and", "latency": 1.1},
            {"kind": "repetitive", "text": "Plants make food, they make food from sunlight, sunlight makes the food, and the food is made in the leaf.", "latency": 8.0},
            {"kind": "incomplete", "text": "Photosynthesis is when the plant takes in carbon dioxide and water and then it uses the", "latency": 11.0},
        ],
    },
    {
        "band": "middle", "subject": "Mathematics", "bloom": "Apply",
        "prompt": "A shirt costs 400 rupees and is sold at a 25% discount. What is the final price?",
        "options": [
            {"kind": "on_task", "text": "Twenty-five percent of 400 is 100 rupees, so the discount is 100. The final price is 400 minus 100, which is 300 rupees.", "latency": 11.0},
            {"kind": "drifting", "text": "My uncle has a clothes shop in the market. He sells shirts too. Discounts are always during festival time.", "latency": 18.5},
            {"kind": "rushed", "text": "300!", "latency": 0.7},
            {"kind": "repetitive", "text": "Twenty five percent off, so off twenty five percent, which is off a hundred, a hundred off.", "latency": 7.2},
            {"kind": "incomplete", "text": "Twenty five percent of four hundred is one hundred, so you subtract that from the", "latency": 10.5},
        ],
    },
    {
        "band": "middle", "subject": "History", "bloom": "Understand",
        "prompt": "Why did people begin to settle near rivers in ancient times?",
        "options": [
            {"kind": "on_task", "text": "Rivers gave people drinking water and water for their crops. The soil near rivers was fertile, so farming was easier, and rivers were also used for travel and trade.", "latency": 10.2},
            {"kind": "drifting", "text": "Rivers, yes. We went to the Subarnarekha last summer with my cousins and it was really hot that day.", "latency": 17.0},
            {"kind": "rushed", "text": "For water because", "latency": 0.9},
            {"kind": "repetitive", "text": "For water, because water, people need water, rivers have water, so water.", "latency": 6.8},
            {"kind": "incomplete", "text": "Rivers gave them water for drinking and for crops, and the soil near the river was", "latency": 11.5},
        ],
    },
    # ── senior ───────────────────────────────────────────────────────
    {
        "band": "senior", "subject": "Physics", "bloom": "Analyze",
        "prompt": "A ball is thrown straight up and returns to the thrower's hand. Compare its velocity and its acceleration at the highest point, and explain why they differ.",
        "options": [
            {"kind": "on_task", "text": "At the highest point the velocity is zero, because the ball has stopped rising and has not yet started falling. The acceleration is still 9.8 metres per second squared downward, because gravity acts on the ball continuously regardless of its velocity. They differ because velocity describes motion and acceleration describes the change in motion.", "latency": 14.5},
            {"kind": "drifting", "text": "So the ball goes up and comes down, and gravity is involved, which reminds me of the cricket match yesterday where the catch was dropped.", "latency": 20.0},
            {"kind": "rushed", "text": "Zero and 9.8!", "latency": 0.8},
            {"kind": "repetitive", "text": "Velocity is zero, zero velocity, and acceleration is gravity, gravity is the acceleration, so gravity.", "latency": 9.0},
            {"kind": "incomplete", "text": "At the top the velocity is zero because it stops for an instant, but the acceleration is still", "latency": 13.0},
        ],
    },
    {
        "band": "senior", "subject": "Biology", "bloom": "Evaluate",
        "prompt": "Some argue that antibiotic resistance is driven mainly by over-prescription, while others point to agricultural use. Which explanation do you find more convincing, and on what evidence?",
        "options": [
            {"kind": "on_task", "text": "Both contribute, but agricultural use is arguably larger in volume, since a majority of antibiotics produced are used in livestock rather than human medicine. Over-prescription matters because it acts directly on human-associated bacteria. The stronger evidence is resistance appearing in farm workers before the wider population, which points to agricultural exposure as an entry route.", "latency": 17.0},
            {"kind": "drifting", "text": "Antibiotics, right. I had a course of them last year when I had a throat infection and I remember the tablets were really bitter.", "latency": 21.0},
            {"kind": "rushed", "text": "Over-prescription obviously", "latency": 0.9},
            {"kind": "repetitive", "text": "Agriculture, mostly agriculture, because agriculture uses antibiotics, lots of antibiotics in agriculture.", "latency": 10.0},
            {"kind": "incomplete", "text": "Both matter, but agricultural use is larger in volume because most antibiotics produced are given to", "latency": 14.0},
        ],
    },
    {
        "band": "senior", "subject": "Economics", "bloom": "Analyze",
        "prompt": "If a government raises interest rates to control inflation, what effects would you expect on borrowing, on investment, and on employment, and why might these effects conflict?",
        "options": [
            {"kind": "on_task", "text": "Higher rates make borrowing more expensive, so households and firms borrow less. Lower borrowing reduces investment, which slows production and can reduce hiring, so employment falls. The conflict is that the same mechanism that cools inflation also cools growth, so the policy trades one problem for another.", "latency": 16.0},
            {"kind": "drifting", "text": "Interest rates are set by the central bank. My father was talking about a home loan last week and the rates had gone up.", "latency": 19.5},
            {"kind": "rushed", "text": "Borrowing falls and", "latency": 1.0},
            {"kind": "repetitive", "text": "Borrowing falls, falls a lot, investment falls, and employment falls, everything falls because rates rose.", "latency": 11.0},
            {"kind": "incomplete", "text": "Higher rates make borrowing dearer, so firms invest less, and when investment slows employment tends to", "latency": 15.0},
        ],
    },
]

# Mirrors agents.state_classifier — surfaced so the UI can draw the line a
# feature had to cross. Kept in one place so a threshold change is visible here.
THRESHOLDS: dict[str, dict] = {
    "topic_shift_score":  {"value": 0.55, "rule": "above → Distracted",  "direction": "above"},
    "engagement_score":   {"value": 0.45, "rule": "below → Impulsive",   "direction": "below"},
    "latency_score":      {"value": 0.60, "rule": "above → Distracted",  "direction": "above"},
    "repetition_score":   {"value": 0.50, "rule": "above → Impulsive",   "direction": "above"},
    "completeness_score": {"value": 0.30, "rule": "below → Impulsive",   "direction": "below"},
    "prematurity_score":  {"value": 0.65, "rule": "above → Impulsive",   "direction": "above"},
}

# Order and presentation metadata for the bar chart.
FEATURE_ORDER: list[dict] = [
    {"key": "topic_shift_score",  "label": "Topic shift",       "hint": "how far the reply drifts from the question"},
    {"key": "engagement_score",   "label": "Engagement",        "hint": "blend of length, topic, completeness, repetition"},
    {"key": "latency_score",      "label": "Latency",           "hint": "response time, normalised 0.5s–25s"},
    {"key": "prematurity_score",  "label": "Prematurity",       "hint": "how much faster than the question warranted"},
    {"key": "completeness_score", "label": "Completeness",      "hint": "does the reply finish its thought"},
    {"key": "repetition_score",   "label": "Repetition",        "hint": "repeated words or repeated sub-words"},
    {"key": "sentiment",          "label": "Sentiment",         "hint": "polarity, −1 to +1 (not used by the rules)"},
]


# ───────────────────────────────────────────────────────── schemas ──
class Option(BaseModel):
    kind: str
    text: str
    latency: float


class QuestionOut(BaseModel):
    band: str
    band_label: str
    band_detail: str
    subject: str
    bloom: str
    prompt: str
    options: list[Option]


class AnswerRequest(BaseModel):
    teacher_prompt: str = Field(min_length=1)
    student_response: str = Field(min_length=1)
    response_latency: float = Field(ge=0.0, le=600.0)


class FeatureBar(BaseModel):
    key: str
    label: str
    hint: str
    value: float
    threshold: float | None = None
    rule: str | None = None
    crossed: bool = False


class AnswerOut(BaseModel):
    attention_state: str
    confidence: float
    reward: float
    tier: str
    intervention: str
    rationale: str
    response_length: int
    bars: list[FeatureBar]
    degraded: bool


class SweepRequest(BaseModel):
    teacher_prompt: str = Field(min_length=1)
    student_response: str = Field(min_length=1)
    response_latency: float = Field(default=8.0, ge=0.0, le=600.0)


class SweepStep(BaseModel):
    n_fillers: int
    text: str
    attention_state: str
    confidence: float
    engagement_score: float
    completeness_score: float
    repetition_score: float


class SweepOut(BaseModel):
    steps: list[SweepStep]
    degraded: bool
    caveat: str


# ───────────────────────────────────────────────────────── helpers ──
_FILLERS = ("um,", "uh,", "like,", "you know,", "er,")


def _embeddings_ok() -> bool:
    try:
        from agents.signal_extractor import _load_model
        return _load_model() is not None
    except Exception:
        return False


def _inject_fillers(text: str, n: int) -> str:
    """Insert n filler tokens at evenly spread word boundaries."""
    if n <= 0:
        return text
    words = text.split()
    if not words:
        return text
    out: list[str] = []
    step = max(1, len(words) // (n + 1))
    placed = 0
    for i, w in enumerate(words):
        if placed < n and i > 0 and i % step == 0:
            out.append(_FILLERS[placed % len(_FILLERS)])
            placed += 1
        out.append(w)
    out.extend(_FILLERS[(placed + k) % len(_FILLERS)] for k in range(n - placed))
    return " ".join(out)


def _score(prompt: str, response: str, latency: float) -> dict:
    from core.pipeline import run_turn

    result = run_turn(
        teacher_prompt=prompt,
        student_response=response,
        response_latency=latency,
        previous_attention_state=None,
        current_bas=50.0,
        bas_history=[],
    )
    if isinstance(result, dict) and result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    f = result.get("features")
    if hasattr(f, "model_dump"):
        f = f.model_dump()
    return {"result": result, "features": f or {}}


# ────────────────────────────────────────────────────────── routes ──
@router.get("/bands")
async def get_bands():
    return {
        "bands": [{"key": k, **v} for k, v in BANDS.items()],
        "note": "Bands select which question is asked and at what Bloom level. "
                "They are not a claim that the classifier behaves differently by age.",
    }


@router.get("/question", response_model=QuestionOut)
async def get_question(
    band: str = Query(default="middle"),
    exclude: str | None = Query(default=None, description="prompt to avoid repeating"),
):
    if band not in BANDS:
        raise HTTPException(status_code=404, detail=f"Unknown band '{band}'.")
    pool = [q for q in QUESTIONS if q["band"] == band]
    fresh = [q for q in pool if q["prompt"] != exclude] or pool
    q = random.choice(fresh)
    opts = list(q["options"])
    random.shuffle(opts)   # so position never gives the answer away
    return QuestionOut(
        band=band,
        band_label=BANDS[band]["label"],
        band_detail=BANDS[band]["detail"],
        subject=q["subject"],
        bloom=q["bloom"],
        prompt=q["prompt"],
        options=[Option(**o) for o in opts],
    )


@router.post("/answer", response_model=AnswerOut)
async def answer(req: AnswerRequest):
    try:
        scored = _score(req.teacher_prompt, req.student_response, req.response_latency)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Pipeline failed: {e}")

    result, f = scored["result"], scored["features"]
    bars: list[FeatureBar] = []
    for spec in FEATURE_ORDER:
        key = spec["key"]
        if key not in f:
            continue
        value = float(f[key])
        th = THRESHOLDS.get(key)
        crossed = False
        if th:
            crossed = value > th["value"] if th["direction"] == "above" else value < th["value"]
        bars.append(FeatureBar(
            key=key, label=spec["label"], hint=spec["hint"], value=round(value, 4),
            threshold=th["value"] if th else None,
            rule=th["rule"] if th else None,
            crossed=crossed,
        ))

    return AnswerOut(
        attention_state=result.get("attention_state") or "Focused",
        confidence=round(float(result.get("confidence", 0.0)), 4),
        reward=round(float(result.get("reward", 0.0)), 2),
        tier=result.get("tier", ""),
        intervention=result.get("intervention", ""),
        rationale=result.get("rationale", ""),
        response_length=int(f.get("response_length", 0)),
        bars=bars,
        degraded=not _embeddings_ok(),
    )


@router.post("/sweep", response_model=SweepOut)
async def sweep(req: SweepRequest):
    """
    Hold one answer fixed and add filler words one at a time.

    This measures how the classifier reacts to disfluency. It is a probe of the
    model, not a study of anyone: no real speech was collected, and nothing here
    supports a claim that any group of children produces more fillers.
    """
    steps: list[SweepStep] = []
    for n in range(0, 6):
        text = _inject_fillers(req.student_response, n)
        try:
            scored = _score(req.teacher_prompt, text, req.response_latency)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Pipeline failed at n={n}: {e}")
        r, f = scored["result"], scored["features"]
        steps.append(SweepStep(
            n_fillers=n,
            text=text,
            attention_state=r.get("attention_state") or "Focused",
            confidence=round(float(r.get("confidence", 0.0)), 4),
            engagement_score=round(float(f.get("engagement_score", 0.0)), 4),
            completeness_score=round(float(f.get("completeness_score", 1.0)), 4),
            repetition_score=round(float(f.get("repetition_score", 0.0)), 4),
        ))

    return SweepOut(
        steps=steps,
        degraded=not _embeddings_ok(),
        caveat="A probe of the model's own sensitivity to disfluency, on one fixed "
               "answer. Not collected from children and not evidence about any group.",
    )
