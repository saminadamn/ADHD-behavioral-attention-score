"""
Unit tests for the Sarvam client. No network: the request is intercepted and
the response is a recorded shape, so these run in CI without a key or credits.

The numbers in test_recorded_round_trip come from a real call made against
Saaras v4 on 2026-12-12 (synthesised with Bulbul, read back in verbatim mode).
"""
from __future__ import annotations

import pytest

from integrations import sarvam
from integrations.sarvam import Word


# ── pure functions ──────────────────────────────────────────────────────────

class TestTokenize:
    def test_drops_punctuation_and_digits(self):
        assert sarvam.tokenize("Um, 42 plants -- grow!") == ["um", "plants", "grow"]

    def test_keeps_devanagari(self):
        assert sarvam.tokenize("पौधे भोजन बनाते") == ["पौधे", "भोजन", "बनाते"]

    def test_empty(self):
        assert sarvam.tokenize("") == []
        assert sarvam.tokenize(None) == []


class TestDisfluency:
    def test_counts_english_fillers(self):
        text = "um plants take in uh carbon dioxide and water and um use sunlight"
        assert sarvam.count_fillers(text) == 3

    def test_clean_answer_scores_zero(self):
        assert sarvam.disfluency_score(
            "Plants take in carbon dioxide and water and use sunlight") == 0.0

    def test_score_is_a_fraction_of_words(self):
        # 3 fillers in 12 words
        text = "um a b uh c d e um f g h i"
        assert sarvam.disfluency_score(text) == pytest.approx(3 / 12)

    def test_empty_text_is_zero_not_an_error(self):
        assert sarvam.disfluency_score("") == 0.0

    def test_extra_vocabulary_is_honoured(self):
        assert sarvam.count_fillers("so anyway so", extra=["so"]) == 2

    def test_grammatical_particles_are_not_fillers(self):
        # "to" and "na" are ordinary Hindi words; flagging them would mark
        # fluent speech as hesitation.
        assert sarvam.count_fillers("to na hi") == 0


class TestSpeechTiming:
    def test_empty_returns_zeros_not_an_error(self):
        t = sarvam.speech_timing([])
        assert t["n_words"] == 0.0 and t["longest_pause"] == 0.0

    def test_onset_is_the_first_word_start(self):
        words = [Word("a", 1.5, 2.0), Word("b", 2.0, 2.5)]
        assert sarvam.speech_timing(words)["onset_seconds"] == 1.5

    def test_longest_pause_is_the_largest_gap(self):
        words = [Word("a", 0.0, 0.5), Word("b", 0.6, 1.0), Word("c", 2.5, 3.0)]
        t = sarvam.speech_timing(words)
        assert t["longest_pause"] == pytest.approx(1.5)
        assert t["mean_pause"] == pytest.approx((0.1 + 1.5) / 2)

    def test_hesitant_speech_has_a_higher_pause_ratio(self):
        fluent  = [Word("a", 0.0, 0.5), Word("b", 0.5, 1.0), Word("c", 1.0, 1.5)]
        halting = [Word("a", 0.0, 0.5), Word("b", 1.5, 2.0), Word("c", 3.0, 3.5)]
        assert (sarvam.speech_timing(halting)["pause_ratio"]
                > sarvam.speech_timing(fluent)["pause_ratio"])

    def test_single_word_has_no_pauses(self):
        t = sarvam.speech_timing([Word("yes", 0.2, 0.6)])
        assert t["longest_pause"] == 0.0 and t["n_words"] == 1.0


# ── transport ───────────────────────────────────────────────────────────────

class TestConfiguration:
    def test_missing_key_raises_rather_than_degrading(self, monkeypatch):
        monkeypatch.delenv("SARVAM_API_KEY", raising=False)
        assert sarvam.is_configured() is False
        with pytest.raises(sarvam.SarvamNotConfigured):
            sarvam.transcribe(b"xx")

    def test_blank_key_counts_as_missing(self, monkeypatch):
        monkeypatch.setenv("SARVAM_API_KEY", "   ")
        assert sarvam.is_configured() is False


class TestRequestShape:
    @staticmethod
    def _capture(monkeypatch, body=None):
        seen = {}

        class FakeResponse:
            status_code = 200
            text = ""
            def json(self):
                return body if body is not None else {
                    "request_id": "r1", "transcript": "hello",
                    "language_code": "en-IN", "language_probability": 1.0,
                }

        def fake_post(url, headers=None, data=None, files=None, timeout=None):
            seen.update(url=url, headers=headers, data=data, files=files)
            return FakeResponse()

        monkeypatch.setenv("SARVAM_API_KEY", "test-key")
        monkeypatch.setattr(sarvam.httpx, "post", fake_post)
        return seen

    def test_sends_key_header_and_v4_model(self, monkeypatch):
        seen = self._capture(monkeypatch)
        sarvam.transcribe(b"audio", mode="verbatim")
        assert seen["headers"]["api-subscription-key"] == "test-key"
        assert seen["data"]["model"] == "saaras:v4"
        assert seen["data"]["mode"] == "verbatim"

    def test_word_timestamps_requested_by_default(self, monkeypatch):
        seen = self._capture(monkeypatch)
        sarvam.transcribe(b"audio")
        assert seen["data"]["timestamp_granularity"] == "word"

    def test_translate_never_asks_for_word_timestamps(self, monkeypatch):
        # The live API returns 400 if both are sent.
        seen = self._capture(monkeypatch)
        sarvam.transcribe(b"audio", mode="translate", word_timestamps=True)
        assert "timestamp_granularity" not in seen["data"]

    def test_rejects_unknown_mode(self, monkeypatch):
        self._capture(monkeypatch)
        with pytest.raises(ValueError):
            sarvam.transcribe(b"audio", mode="summarise")

    def test_rejects_empty_audio(self, monkeypatch):
        self._capture(monkeypatch)
        with pytest.raises(ValueError):
            sarvam.transcribe(b"")

    def test_rejects_overlong_keyterm(self, monkeypatch):
        self._capture(monkeypatch)
        with pytest.raises(ValueError):
            sarvam.transcribe(b"audio", keyterms=["x" * 65])

    def test_keyterms_are_capped_at_fifty(self, monkeypatch):
        seen = self._capture(monkeypatch)
        sarvam.transcribe(b"audio", keyterms=[f"t{i}" for i in range(80)])
        assert len(seen["data"]["keyterms"].split(",")) == 50


class TestErrorMapping:
    @staticmethod
    def _status(monkeypatch, code, text="{}"):
        class FakeResponse:
            status_code = code
            def json(self): return {}
        FakeResponse.text = text
        monkeypatch.setenv("SARVAM_API_KEY", "k")
        monkeypatch.setattr(sarvam.httpx, "post",
                            lambda *a, **k: FakeResponse())

    @pytest.mark.parametrize("code,needle", [
        (401, "key"), (402, "credits"), (429, "rate limit"), (500, "500"),
    ])
    def test_status_codes_become_readable_errors(self, monkeypatch, code, needle):
        self._status(monkeypatch, code, text="server said no")
        with pytest.raises(sarvam.SarvamError, match=needle):
            sarvam.transcribe(b"audio")

    def test_transport_failure_is_wrapped(self, monkeypatch):
        import httpx as _httpx
        monkeypatch.setenv("SARVAM_API_KEY", "k")
        def boom(*a, **k): raise _httpx.ConnectTimeout("timed out")
        monkeypatch.setattr(sarvam.httpx, "post", boom)
        with pytest.raises(sarvam.SarvamError, match="could not reach"):
            sarvam.transcribe(b"audio")


class TestRecordedRoundTrip:
    """A real Saaras v4 verbatim response, replayed offline."""

    BODY = {
        "request_id": "20261212_recorded",
        "transcript": "um plants take in uh carbon dioxide and water and um use sunlight to make food.",
        "language_code": "en-IN",
        "language_probability": 1.0,
        "words": [
            {"text": "um",      "start": 0.007, "end": 0.35},
            {"text": "plants",  "start": 0.60,  "end": 1.05},
            {"text": "take",    "start": 1.05,  "end": 1.30},
            {"text": "in",      "start": 1.30,  "end": 1.48},
            {"text": "uh",      "start": 1.94,  "end": 2.20},
            {"text": "carbon",  "start": 2.30,  "end": 2.80},
        ],
    }

    def test_parses_and_scores(self, monkeypatch):
        seen = TestRequestShape._capture(monkeypatch, body=self.BODY)
        t = sarvam.transcribe(b"audio", mode="verbatim")
        assert seen["data"]["mode"] == "verbatim"
        assert t.language_code == "en-IN"
        assert len(t.words) == 6
        assert sarvam.count_fillers(t.transcript) == 3

        timing = sarvam.speech_timing(t.words)
        assert timing["onset_seconds"] == 0.007
        # The gap before "uh" is the longest stall in the clip.
        assert timing["longest_pause"] == pytest.approx(0.46, abs=0.01)
