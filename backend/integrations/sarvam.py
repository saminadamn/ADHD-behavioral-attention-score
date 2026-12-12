"""
Sarvam AI speech-to-text client, and the behavioural features it makes possible.

Why this exists
---------------
Every feature in this project is currently computed from typed English text, and
the response latency comes from a synthetic column rather than from a child. Two
of the three limitations written up in the Try It page follow directly from that:
the classifier cannot see disfluency, and it has never been given a real pause.

Saaras v4 closes both in a single call:

  * ``mode="verbatim"`` returns word-for-word text **with fillers kept in**, so
    "um" and "uh" survive to be counted instead of being tidied away.
  * ``timestamp_granularity="word"`` returns ``{text, start, end}`` per word, so
    the delay before a child starts speaking, and every pause inside the answer,
    are measured rather than drawn from a distribution.
  * ``mode="translate"`` returns English, so the existing all-MiniLM-L6-v2 topic
    shift keeps working on Hindi speech without retraining anything.

Nothing here is wired into the classifier yet. The functions below produce
numbers; deciding which of them earn a place in the feature set, and at what
threshold, needs real classroom audio that this project does not have.

Configuration
-------------
Set ``SARVAM_API_KEY`` in the backend ``.env``. Without it every call raises
:class:`SarvamNotConfigured` — deliberately loud, never a silent fallback. A
silent fallback is exactly how the sentence-transformer outage went unnoticed
while it scored correct answers as total topic changes.

Docs: https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/rest-api
"""
from __future__ import annotations

import logging
import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

import httpx

logger = logging.getLogger(__name__)

STT_URL = "https://api.sarvam.ai/speech-to-text"
DEFAULT_MODEL = "saaras:v4"
MAX_REST_SECONDS = 30  # REST cap; longer audio needs the Batch API

VALID_MODES = ("transcribe", "translate", "verbatim", "translit", "codemix")

# English fillers are unambiguous: none of these carry meaning in a school answer.
_FILLERS_EN = frozenset({
    "um", "umm", "ummm", "uh", "uhh", "uhhh", "er", "erm", "hmm", "hmmm",
    "eh", "ah", "mmm", "mm",
})

# Hindi and Hinglish fillers. Provisional: this list is written from common
# usage, not validated against classroom recordings, and some of these words
# are legitimate in other contexts ("matlab" can genuinely mean "meaning").
# Deliberately conservative — grammatical particles such as "to", "na" and "hi"
# are excluded because excluding a real filler is cheaper than flagging ordinary
# speech as hesitation. Validate before this list is used for any claim.
_FILLERS_HI = frozenset({
    "matlab", "yaani", "yani", "arre", "arrey", "haan",
    "मतलब", "यानी", "अरे", "हाँ", "हम्म", "अं", "उम्म",
})

FILLERS = _FILLERS_EN | _FILLERS_HI



class SarvamError(RuntimeError):
    """Any failure talking to Sarvam."""


class SarvamNotConfigured(SarvamError):
    """SARVAM_API_KEY is absent. Raised instead of degrading quietly."""


@dataclass(frozen=True)
class Word:
    text: str
    start: float
    end: float

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


@dataclass(frozen=True)
class Transcription:
    transcript: str
    mode: str
    language_code: str | None = None
    language_probability: float | None = None
    words: list[Word] = field(default_factory=list)
    request_id: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


def api_key() -> str | None:
    key = os.getenv("SARVAM_API_KEY", "").strip()
    return key or None


def is_configured() -> bool:
    return api_key() is not None


def transcribe(
    audio: bytes,
    *,
    filename: str = "audio.wav",
    content_type: str = "audio/wav",
    mode: str = "transcribe",
    model: str = DEFAULT_MODEL,
    language_code: str | None = None,
    keyterms: Sequence[str] | None = None,
    word_timestamps: bool = True,
    timeout: float = 30.0,
) -> Transcription:
    """
    Send one short clip to Saaras and return the transcript.

    ``mode`` is the lever that matters here: "verbatim" keeps fillers, while
    "translate" cleans them up. Ask for verbatim when the point is to measure
    hesitation, and translate when the point is to feed the English-only
    topic-shift encoder. One answer therefore costs two calls if both are
    wanted; there is no mode that returns English and fillers together.

    Word timestamps are silently skipped for mode="translate" — the API returns
    400 if both are requested. Every other mode supports them.

    Raises SarvamNotConfigured when no key is set, and SarvamError on any
    transport or API failure. Never returns a partial or guessed result.
    """
    key = api_key()
    if key is None:
        raise SarvamNotConfigured(
            "SARVAM_API_KEY is not set. Add it to backend/.env. "
            "Refusing to continue rather than return a transcript that is not real."
        )
    if mode not in VALID_MODES:
        raise ValueError(f"mode must be one of {VALID_MODES}, got {mode!r}")
    if not audio:
        raise ValueError("audio is empty")

    data: dict[str, str] = {"model": model, "mode": mode}
    if language_code:
        data["language_code"] = language_code
    # Verified against the live API: translate mode rejects the request outright
    # with "'word' timestamps are not supported in mode 'translate'". Asking for
    # both is a 400, not a degraded response, so drop the flag rather than fail.
    if word_timestamps and mode != "translate":
        data["timestamp_granularity"] = "word"
    if keyterms:
        terms = [t for t in keyterms if t][:50]
        for t in terms:
            if len(t) > 64:
                raise ValueError(f"keyterm longer than 64 characters: {t[:70]!r}")
        if terms:
            data["keyterms"] = ",".join(terms)

    try:
        resp = httpx.post(
            STT_URL,
            headers={"api-subscription-key": key},
            data=data,
            files={"file": (filename, audio, content_type)},
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        raise SarvamError(f"could not reach Sarvam: {exc}") from exc

    if resp.status_code == 401:
        raise SarvamError("Sarvam rejected the API key (401).")
    if resp.status_code == 402:
        raise SarvamError("Sarvam credits exhausted (402). Top up in the dashboard.")
    if resp.status_code == 429:
        raise SarvamError("Sarvam rate limit hit (429). Retry later or raise the plan.")
    if resp.status_code >= 400:
        raise SarvamError(f"Sarvam returned {resp.status_code}: {resp.text[:300]}")

    try:
        body = resp.json()
    except ValueError as exc:
        raise SarvamError("Sarvam returned a non-JSON body") from exc

    words = [
        Word(text=str(w.get("text", "")),
             start=float(w.get("start", 0.0)),
             end=float(w.get("end", 0.0)))
        for w in (body.get("words") or [])
        if isinstance(w, dict)
    ]
    return Transcription(
        transcript=str(body.get("transcript", "")),
        mode=mode,
        language_code=body.get("language_code"),
        language_probability=body.get("language_probability"),
        words=words,
        request_id=body.get("request_id"),
        raw=body,
    )


# ── features the transcript makes available ─────────────────────────────────

def tokenize(text: str) -> list[str]:
    r"""
    Words only, lowercased. Drops digits and punctuation.

    Not a regex. In Python's ``re``, ``\w`` covers letters but not Unicode
    combining marks, and every Devanagari vowel sign is one: a naive
    ``[^\W\d_]+`` splits "पौधे" into "प" and "ध" and throws the matras away,
    which would silently wreck filler counting in exactly the language this
    integration exists to support. Letters and marks are kept together here, so
    the same code works for Devanagari, Bengali, Tamil and Latin diacritics.
    """
    out: list[str] = []
    cur: list[str] = []
    for ch in text or "":
        if ch.isalpha() or unicodedata.category(ch).startswith("M"):
            cur.append(ch)
        elif cur:
            out.append("".join(cur).lower())
            cur = []
    if cur:
        out.append("".join(cur).lower())
    return out


def count_fillers(text: str, extra: Iterable[str] = ()) -> int:
    vocab = FILLERS | {str(w).lower() for w in extra}
    return sum(1 for tok in tokenize(text) if tok in vocab)


def disfluency_score(text: str, extra: Iterable[str] = ()) -> float:
    """
    Fraction of words that are fillers, 0..1.

    Only meaningful on a ``verbatim`` transcript. The other modes remove
    fillers, so this returns ~0 for them and that zero means nothing.
    """
    toks = tokenize(text)
    if not toks:
        return 0.0
    return count_fillers(text, extra) / len(toks)


def speech_timing(words: Sequence[Word]) -> dict[str, float]:
    """
    Timing measures from word-level timestamps.

    ``onset_seconds`` is the real counterpart of the synthetic
    ``response_latency_seconds`` column: how long the child waited before
    saying the first word. The pause measures are new — the existing feature
    set has nothing that can see a mid-answer stall.

    Returns zeros for empty input rather than raising, because a clip with no
    recognised words is a legitimate outcome, not an error.
    """
    if not words:
        return {
            "onset_seconds": 0.0, "speech_seconds": 0.0, "n_words": 0.0,
            "words_per_second": 0.0, "longest_pause": 0.0,
            "mean_pause": 0.0, "pause_ratio": 0.0,
        }

    onset = max(0.0, words[0].start)
    last_end = max(w.end for w in words)
    span = max(0.0, last_end - words[0].start)

    gaps = [
        max(0.0, nxt.start - cur.end)
        for cur, nxt in zip(words, words[1:])
    ]
    total_gap = sum(gaps)

    return {
        "onset_seconds": round(onset, 3),
        "speech_seconds": round(span, 3),
        "n_words": float(len(words)),
        "words_per_second": round(len(words) / span, 3) if span > 0 else 0.0,
        "longest_pause": round(max(gaps), 3) if gaps else 0.0,
        "mean_pause": round(total_gap / len(gaps), 3) if gaps else 0.0,
        "pause_ratio": round(total_gap / span, 3) if span > 0 else 0.0,
    }
