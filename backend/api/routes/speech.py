"""
Spoken-answer endpoint: audio in, classification out.

This is the first path in the project where a feature value comes from a child
rather than from a generator. Two calls are made per clip, because Saaras has
no mode that returns English and fillers at once:

  verbatim  -> fillers kept, word timestamps -> disfluency and pause measures
  translate -> English text -> the existing MiniLM topic-shift encoder

The second call is what lets a Hindi answer run through an English-only
classifier without retraining anything.

Response latency needs care. The word timestamps give the silence before the
first word *inside the recording*, which equals the child's thinking time only
if recording began the moment the question ended. Trim the file, or start
recording late, and that silence disappears while the real wait does not. The
caller therefore passes ``wait_seconds`` — the gap between the question ending
and recording starting — and the two are added. Without it the onset alone is
used and the response says so, because a latency of 0.01s trips the impulsive
rule (< 0.12) and would make every answer look impulsive.

The disfluency and pause numbers are returned alongside but are NOT fed to the
classifier: no threshold for them has been established on real classroom audio,
and inventing one would repeat the circularity the rest of this project is
careful to avoid.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from integrations import sarvam

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/speech", tags=["speech"])

MAX_BYTES = 10 * 1024 * 1024  # a 30s clip is far smaller; this is a guard


class SpeechStatus(BaseModel):
    configured: bool
    model: str
    max_seconds: int
    note: str


class SpeechAnalysis(BaseModel):
    transcript_verbatim: str
    transcript_english: str
    language_code: str | None
    language_probability: float | None

    n_words: int
    n_fillers: int
    response_latency: float | None = None
    disfluency_score: float
    timing: dict[str, float]

    attention_state: str | None = None
    confidence: float | None = None
    reward: float | None = None
    tier: str | None = None
    intervention: str | None = None
    features: dict[str, float] | None = None

    classifier_note: str


@router.get("/status", response_model=SpeechStatus)
def status() -> SpeechStatus:
    return SpeechStatus(
        configured=sarvam.is_configured(),
        model=sarvam.DEFAULT_MODEL,
        max_seconds=sarvam.MAX_REST_SECONDS,
        note=("Ready." if sarvam.is_configured()
              else "SARVAM_API_KEY is not set; this endpoint will return 503."),
    )


@router.post("/analyze", response_model=SpeechAnalysis)
async def analyze(
    audio: UploadFile = File(...),
    teacher_prompt: str = Form(...),
    classify: bool = Form(True),
    wait_seconds: float | None = Form(None),
) -> SpeechAnalysis:
    if not sarvam.is_configured():
        raise HTTPException(
            status_code=503,
            detail="Speech input is not configured. Set SARVAM_API_KEY in backend/.env.",
        )

    raw = await audio.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty audio upload.")
    if len(raw) > MAX_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Audio is {len(raw)//1024} KB. The REST API accepts clips up to "
                   f"{sarvam.MAX_REST_SECONDS}s; use the Batch API for longer recordings.",
        )

    filename = audio.filename or "audio.wav"
    content_type = audio.content_type or "audio/wav"

    try:
        verbatim = sarvam.transcribe(
            raw, filename=filename, content_type=content_type,
            mode="verbatim", word_timestamps=True,
        )
        english = sarvam.transcribe(
            raw, filename=filename, content_type=content_type,
            mode="translate", word_timestamps=False,
        )
    except sarvam.SarvamNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except sarvam.SarvamError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    timing = sarvam.speech_timing(verbatim.words)
    n_fillers = sarvam.count_fillers(verbatim.transcript)

    out = SpeechAnalysis(
        transcript_verbatim=verbatim.transcript,
        transcript_english=english.transcript,
        language_code=verbatim.language_code,
        language_probability=verbatim.language_probability,
        n_words=len(sarvam.tokenize(verbatim.transcript)),
        n_fillers=n_fillers,
        disfluency_score=round(sarvam.disfluency_score(verbatim.transcript), 4),
        timing=timing,
        classifier_note=(
            "Disfluency and pause measures are reported but not scored: no "
            "threshold for them has been validated on real classroom audio."
        ),
    )

    if not classify:
        return out

    if not english.transcript.strip():
        out.classifier_note = "No speech recognised, so the classifier was not run."
        return out

    from core.pipeline import run_turn

    if wait_seconds is None:
        latency = timing["onset_seconds"]
        latency_note = (
            f"Latency {latency:.3f}s is the silence inside the recording only. "
            "Pass wait_seconds (question end to recording start) for a real "
            "figure; a near-zero latency trips the impulsive rule on its own."
        )
    else:
        if wait_seconds < 0:
            raise HTTPException(status_code=400, detail="wait_seconds cannot be negative.")
        latency = wait_seconds + timing["onset_seconds"]
        latency_note = (
            f"Latency {latency:.3f}s = {wait_seconds:.3f}s before recording "
            f"+ {timing['onset_seconds']:.3f}s of silence inside it."
        )

    result = run_turn(
        teacher_prompt=teacher_prompt,
        student_response=english.transcript,
        response_latency=latency,
        previous_attention_state=None,
        current_bas=50.0,
        bas_history=[],
    )
    feats = result.get("features")
    if hasattr(feats, "model_dump"):
        feats = feats.model_dump()

    out.response_latency = round(latency, 3)
    out.attention_state = result.get("attention_state")
    out.confidence = result.get("confidence")
    out.reward = result.get("reward")
    out.tier = result.get("tier")
    out.intervention = result.get("intervention")
    out.features = {k: round(float(v), 4) for k, v in (feats or {}).items()
                    if isinstance(v, (int, float))}
    out.classifier_note = (
        "Classified from the English translation. " + latency_note + " "
        + out.classifier_note
    )
    return out
