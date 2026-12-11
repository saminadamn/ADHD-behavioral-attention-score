"""
Classroom roster — the teacher-facing multi-student view.

Every other endpoint scores one turn in isolation. A teacher does not have one
student; they have forty, and the question that matters during a lesson is
*which child has lost the thread right now*. This module keeps one BAS
trajectory per student for the duration of a class session and sorts the roster
by who needs attention most.

State lives in process memory only. It is cleared when the server restarts, and
on a free hosting tier it is cleared whenever the instance sleeps. Persisting a
child's attention record across weeks — which is what the pilot proposes — needs
a datastore and a consent model, and is deliberately not done here.
"""
from __future__ import annotations

import statistics
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/classroom", tags=["classroom"])

_MAX_STUDENTS = 60
_MAX_CLASSES = 50

# class_id -> {"name": str, "created": str, "students": {student_id: dict}}
_CLASSES: dict[str, dict] = {}


# ───────────────────────────────────────────────────────────── models ──
class StudentView(BaseModel):
    id: str
    name: str
    current_bas: float
    tier: str
    last_state: str | None = None
    last_confidence: float = 0.0
    last_intervention: str = ""
    last_rationale: str = ""
    bas_history: list[float] = Field(default_factory=list)
    turns: int = 0
    n_focused: int = 0
    n_distracted: int = 0
    n_impulsive: int = 0
    iiv: float = 0.0
    simulated: bool = False


class ClassroomView(BaseModel):
    class_id: str
    name: str
    created: str
    students: list[StudentView]
    n_students: int
    n_needing_attention: int
    class_mean_bas: float
    any_simulated: bool


class AddStudentRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class TurnRequest(BaseModel):
    student_id: str
    teacher_prompt: str = Field(min_length=1)
    student_response: str = Field(min_length=1)
    response_latency: float = Field(ge=0.0, le=600.0)


class SeedRequest(BaseModel):
    name: str = Field(default="Class VII-B — Demonstration", max_length=80)


# ───────────────────────────────────────────────────────────── helpers ──
# A student who has not answered yet has no tier. Showing one would imply the
# system had judged a child it has seen no evidence from.
TIER_PENDING = "PENDING"


def _new_student(name: str, simulated: bool = False) -> dict:
    return {
        "id": uuid.uuid4().hex[:8],
        "name": name.strip(),
        "current_bas": 50.0,
        "tier": TIER_PENDING,
        "last_state": None,
        "last_confidence": 0.0,
        "last_intervention": "",
        "last_rationale": "",
        "bas_history": [],
        "rewards": [],
        "turns": 0,
        "n_focused": 0,
        "n_distracted": 0,
        "n_impulsive": 0,
        "simulated": simulated,
    }


def _to_view(s: dict) -> StudentView:
    rewards = s["rewards"]
    return StudentView(
        id=s["id"],
        name=s["name"],
        current_bas=round(s["current_bas"], 1),
        tier=s["tier"],
        last_state=s["last_state"],
        last_confidence=s["last_confidence"],
        last_intervention=s["last_intervention"],
        last_rationale=s["last_rationale"],
        bas_history=[round(b, 1) for b in s["bas_history"]],
        turns=s["turns"],
        n_focused=s["n_focused"],
        n_distracted=s["n_distracted"],
        n_impulsive=s["n_impulsive"],
        iiv=round(statistics.pstdev(rewards), 2) if len(rewards) > 1 else 0.0,
        simulated=s["simulated"],
    )


_TIER_URGENCY = {"BREAK": 0, "SIMPLIFY": 1, "ENCOURAGE": 2, "SUSTAIN": 3, TIER_PENDING: 8}


def _roster(class_id: str) -> ClassroomView:
    cls = _CLASSES.get(class_id)
    if cls is None:
        raise HTTPException(status_code=404, detail=f"No class '{class_id}'. Seed or create it first.")

    views = [_to_view(s) for s in cls["students"].values()]
    # Most urgent first: lowest tier, then lowest score. A teacher reads top-left.
    views.sort(key=lambda v: (_TIER_URGENCY.get(v.tier, 9), v.current_bas, v.name))

    scored = [v.current_bas for v in views if v.turns > 0]
    return ClassroomView(
        class_id=class_id,
        name=cls["name"],
        created=cls["created"],
        students=views,
        n_students=len(views),
        n_needing_attention=sum(1 for v in views if v.tier in ("BREAK", "SIMPLIFY")),
        class_mean_bas=round(sum(scored) / len(scored), 1) if scored else 50.0,
        any_simulated=any(v.simulated for v in views),
    )


def _apply(student: dict, label: str, confidence: float, reward: float) -> None:
    """Commit one scored turn to a student's record."""
    from agents.bas_tracker import BAS_MAX, BAS_MIN
    from agents.intervention_generator import get_intervention

    student["current_bas"] = max(BAS_MIN, min(BAS_MAX, student["current_bas"] + reward))
    student["bas_history"].append(student["current_bas"])
    student["rewards"].append(reward)
    student["last_state"] = label
    student["last_confidence"] = round(confidence, 4)
    student["turns"] += 1
    student[f"n_{label.lower()}"] += 1

    rec = get_intervention(student["current_bas"], label)
    student["tier"] = rec["tier"]
    student["last_intervention"] = rec["intervention"]
    student["last_rationale"] = rec["rationale"]


# ───────────────────────────────────────────────────────────── routes ──
@router.post("/{class_id}/seed", response_model=ClassroomView)
async def seed_class(class_id: str, req: SeedRequest):
    """
    Create a class pre-populated with scripted trajectories.

    The turns are generated from attention-state sequences, not from real
    children and not by running the text pipeline — every seeded student is
    flagged `simulated: true` so the distinction is visible in the interface.
    Its purpose is to make the roster legible on first load.
    """
    from agents.reward_modeler import compute_reward

    if len(_CLASSES) >= _MAX_CLASSES and class_id not in _CLASSES:
        raise HTTPException(status_code=429, detail="Too many active classes on this instance.")

    F, D, I = "Focused", "Distracted", "Impulsive"
    # Scripted sequences spanning the range a teacher would actually see.
    # Chosen to span all four support tiers, so the roster shows a teacher the
    # full range rather than clustering at the ceiling.
    roster: list[tuple[str, list[str]]] = [
        ("Priya Singh",      [F, F, F, F, F, F, F, F, F, F]),  # saturates at 100
        ("Aarti Kumari",     [F, F, D, F, F, D, F, F, D, F]),  # SUSTAIN
        ("Sneha Tirkey",     [F, D, F, F, D, F, D, F, F, D]),  # ENCOURAGE
        ("Anjali Devi",      [F, F, D, D, F, D, F, F, D, D]),  # ENCOURAGE
        ("Vikash Oraon",     [F, D, F, D, D, F, D, D, F, D]),  # SIMPLIFY
        ("Rohit Mahto",      [F, D, D, F, D, D, F, D, D, D]),  # SIMPLIFY
        ("Imran Ansari",     [I, I, D, I, I, D, I, I, I, D]),  # SIMPLIFY, impulsive
        ("Suraj Munda",      [I, I, D, I, I, I, D, I, I, I]),  # BREAK
    ]

    students: dict[str, dict] = {}
    for name, sequence in roster:
        s = _new_student(name, simulated=True)
        prev = None
        for label in sequence:
            _apply(s, label, 1.0, compute_reward(prev, label))
            prev = label
        students[s["id"]] = s

    _CLASSES[class_id] = {
        "name": req.name,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "students": students,
    }
    return _roster(class_id)


@router.get("/{class_id}", response_model=ClassroomView)
async def get_class(class_id: str):
    return _roster(class_id)


@router.post("/{class_id}/students", response_model=ClassroomView)
async def add_student(class_id: str, req: AddStudentRequest):
    cls = _CLASSES.get(class_id)
    if cls is None:
        if len(_CLASSES) >= _MAX_CLASSES:
            raise HTTPException(status_code=429, detail="Too many active classes on this instance.")
        cls = _CLASSES[class_id] = {
            "name": "Untitled class",
            "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "students": {},
        }
    if len(cls["students"]) >= _MAX_STUDENTS:
        raise HTTPException(status_code=400, detail=f"A class holds at most {_MAX_STUDENTS} students.")

    s = _new_student(req.name)
    cls["students"][s["id"]] = s
    return _roster(class_id)


@router.post("/{class_id}/turn", response_model=ClassroomView)
async def submit_turn(class_id: str, req: TurnRequest):
    """
    Score one real turn for one student and fold it into that student's record.

    This runs the full pipeline, so the resulting turn is *not* simulated. A
    student who was seeded keeps its `simulated` flag, because its earlier
    history still came from a script.
    """
    cls = _CLASSES.get(class_id)
    if cls is None:
        raise HTTPException(status_code=404, detail=f"No class '{class_id}'.")
    student = cls["students"].get(req.student_id)
    if student is None:
        raise HTTPException(status_code=404, detail="No such student in this class.")

    try:
        from core.pipeline import run_turn

        result = run_turn(
            teacher_prompt=req.teacher_prompt,
            student_response=req.student_response,
            response_latency=req.response_latency,
            previous_attention_state=student["last_state"],
            current_bas=student["current_bas"],
            bas_history=list(student["bas_history"]),
        )
    except Exception as e:  # pragma: no cover - surfaced to the caller
        raise HTTPException(status_code=500, detail=f"Pipeline failed: {e}")

    if isinstance(result, dict) and result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])

    label = result.get("attention_state")
    if not label:
        raise HTTPException(status_code=500, detail="Pipeline returned no attention state.")

    _apply(student, label, float(result.get("confidence", 0.0)), float(result.get("reward", 0.0)))
    return _roster(class_id)


@router.delete("/{class_id}", response_model=dict)
async def reset_class(class_id: str):
    existed = _CLASSES.pop(class_id, None) is not None
    return {"class_id": class_id, "cleared": existed}
