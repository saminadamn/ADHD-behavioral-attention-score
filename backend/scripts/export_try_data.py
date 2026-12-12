"""
Precompute every result the static "Try It" page shows, using the real pipeline.

The static site (github.com/saminadamn/behavioral-attention-score) has no Python
runtime and cannot load a sentence-transformer in the browser. Rather than
approximate the encoder in JavaScript — a word-overlap stand-in scores a
correctly reworded answer as a total topic change, which would make every
number on the page wrong — this script runs the curated question bank through
the real engine once and writes the output as JSON. The page then replays
genuine engine results offline.

Refuses to run if the embedding model is unavailable, so a degraded run can
never be baked into the published data.

Run:
    cd backend
    python scripts/export_try_data.py [--out ../../BAS-minor/web/data/try.json]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

# transformers probes every backend on import. This machine has TensorFlow with
# Keras 3, which transformers 4.x refuses, so the import dies before torch is
# ever tried. Only the torch path is wanted here.
os.environ.setdefault("USE_TF", "0")
os.environ.setdefault("USE_JAX", "0")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.routes.practice import (  # noqa: E402
    BANDS, FEATURE_ORDER, QUESTIONS, THRESHOLDS, _inject_fillers,
)

SWEEP_MAX = 5


def _git_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], text=True,
            stderr=subprocess.DEVNULL).strip()
    except Exception:
        return "unknown"


def _score(prompt: str, response: str, latency: float) -> dict:
    from core.pipeline import run_turn

    r = run_turn(
        teacher_prompt=prompt, student_response=response,
        response_latency=latency, previous_attention_state=None,
        current_bas=50.0, bas_history=[],
    )
    f = r.get("features")
    if hasattr(f, "model_dump"):
        f = f.model_dump()
    return {"result": r, "features": f or {}}


def _bars(features: dict) -> list[dict]:
    out = []
    for spec in FEATURE_ORDER:
        key = spec["key"]
        if key not in features:
            continue
        value = round(float(features[key]), 4)
        th = THRESHOLDS.get(key)
        crossed = False
        if th:
            crossed = value > th["value"] if th["direction"] == "above" else value < th["value"]
        out.append({
            "key": key, "label": spec["label"], "hint": spec["hint"], "value": value,
            "threshold": th["value"] if th else None,
            "rule": th["rule"] if th else None,
            "crossed": crossed,
        })
    return out



def _patch_encoder_if_needed() -> None:
    """
    Work around a local torch/numpy ABI mismatch, without touching the engine.

    torch 2.3.1 here was built against numpy 1.x while numpy 2.0 is installed,
    so tensor.numpy() raises "Numpy is not available" and every encode() call
    fails. The extractor catches that and falls back to word overlap silently —
    which is the real reason the encoder looks dead on this machine, and why a
    freshly deployed server behaves differently from a local one.

    The embeddings themselves are unaffected: this only swaps the tensor ->
    Python conversion from .numpy() to .tolist(). Values are the genuine
    all-MiniLM-L6-v2 outputs. Production code is not modified.
    """
    import torch
    import agents.signal_extractor as sx

    try:
        torch.ones(1).numpy()
        return  # conversion works; nothing to patch
    except Exception:
        pass

    from sentence_transformers import SentenceTransformer
    real = SentenceTransformer("all-MiniLM-L6-v2")

    class _ListEncoder:
        def encode(self, texts, **kw):
            kw.pop("convert_to_tensor", None)
            return real.encode(texts, convert_to_tensor=True, **kw).cpu().tolist()

    enc = _ListEncoder()
    sx._load_model = lambda: enc
    print("note: tensor->list conversion patched around the local numpy 2.0 / "
          "torch 2.3.1 mismatch; embeddings are unchanged")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "..",
        "BAS-minor", "web", "data", "try.json"))
    args = ap.parse_args()

    _patch_encoder_if_needed()

    from agents.signal_extractor import _load_model
    if _load_model() is None:
        print("REFUSING: the sentence-transformer did not load.\n"
              "Topic shift would fall back to word overlap and every value written\n"
              "here would be wrong. Install sentence-transformers and re-run.",
              file=sys.stderr)
        return 2
    print("embedding model loaded — computing real values")

    questions = []
    for qi, q in enumerate(QUESTIONS):
        opts = []
        for o in q["options"]:
            scored = _score(q["prompt"], o["text"], o["latency"])
            r, f = scored["result"], scored["features"]

            sweep = []
            for n in range(SWEEP_MAX + 1):
                text = _inject_fillers(o["text"], n)
                s = _score(q["prompt"], text, o["latency"])
                sf, sr = s["features"], s["result"]
                sweep.append({
                    "n_fillers": n,
                    "text": text,
                    "attention_state": sr.get("attention_state"),
                    "confidence": round(float(sr.get("confidence", 0.0)), 4),
                    "engagement_score": round(float(sf.get("engagement_score", 0.0)), 4),
                    "completeness_score": round(float(sf.get("completeness_score", 1.0)), 4),
                    "repetition_score": round(float(sf.get("repetition_score", 0.0)), 4),
                })

            opts.append({
                "kind": o["kind"],
                "text": o["text"],
                "latency": o["latency"],
                "attention_state": r.get("attention_state"),
                "confidence": round(float(r.get("confidence", 0.0)), 4),
                "reward": round(float(r.get("reward", 0.0)), 2),
                "tier": r.get("tier", ""),
                "intervention": r.get("intervention", ""),
                "rationale": r.get("rationale", ""),
                "response_length": int(f.get("response_length", 0)),
                "bars": _bars(f),
                "sweep": sweep,
            })
            print(f"  [{q['band']:7s}] {o['kind']:8s} -> {r.get('attention_state')}")

        questions.append({
            "band": q["band"], "subject": q["subject"], "bloom": q["bloom"],
            "prompt": q["prompt"], "options": opts,
        })

    # Ship the chaining rules with the data. The static page runs a five-turn
    # quiz, and the reward for a turn depends on the previous state, so it
    # cannot reuse the single-turn rewards computed above. Reading the real
    # constants here keeps the page's arithmetic identical to the engine's
    # instead of a copy that drifts.
    from agents.reward_modeler import _REWARD, _MIN_CLASSIFIER_CONFIDENCE
    from agents.bas_tracker import BAS_INITIAL, BAS_MIN, BAS_MAX, MA_WINDOW

    engine_rules = {
        "reward_matrix": {(k or "START"): v for k, v in _REWARD.items()},
        "min_confidence": _MIN_CLASSIFIER_CONFIDENCE,
        "bas_initial": BAS_INITIAL,
        "bas_min": BAS_MIN,
        "bas_max": BAS_MAX,
        "ma_window": MA_WINDOW,
        # intervention_generator.get_tier, highest cut first
        "tiers": [[75, "SUSTAIN"], [50, "ENCOURAGE"], [25, "SIMPLIFY"], [None, "BREAK"]],
    }

    payload = {
        "engine_rules": engine_rules,
        "meta": {
            "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "engine": "ADHD-behavioral-attention-score",
            "engine_commit": _git_commit(),
            "embedding_model": "all-MiniLM-L6-v2",
            "note": "Precomputed with the live FastAPI classifier, not approximated "
                    "in the browser. Regenerate with backend/scripts/export_try_data.py.",
        },
        "bands": [{"key": k, **v} for k, v in BANDS.items()],
        "thresholds": THRESHOLDS,
        "questions": questions,
    }

    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=1, ensure_ascii=False)

    n_opts = sum(len(q["options"]) for q in questions)
    print(f"\nwrote {out}")
    print(f"{len(questions)} questions, {n_opts} options, "
          f"{n_opts * (SWEEP_MAX + 1)} scored turns")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
