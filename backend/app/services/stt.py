"""faster-whisper model: loaded once at startup, shared by all sessions."""
from __future__ import annotations

import asyncio
import logging
import time

import numpy as np

from ..config import Settings
from .streaming import SAMPLE_RATE, TranscribeResult, Word

log = logging.getLogger(__name__)

# Whisper has no "Hinglish" language. A short example in the initial prompt tells it which
# style to continue in. Measured on a Hindi+English clip (see README):
#   language="en" + Roman prompt      -> faithful Roman Hinglish ("Kal suba hum team meeting karenge")
#   language="hi" + mixed prompt      -> Devanagari Hindi with English words in Latin script
#   auto-detect, no prompt            -> often *translates* Hindi to English, or writes English in Devanagari
STYLE = {
    "roman": ("en", "Namaste, aaj ki meeting mein hum project deadline discuss karenge. Please sab ready rehna."),
    "devanagari": ("hi", "नमस्ते, आज की meeting में हम project deadline discuss करेंगे। Please सब ready रहना।"),
    "auto": (None, ""),
}


class WhisperSTT:
    def __init__(self, settings: Settings) -> None:
        from faster_whisper import WhisperModel  # heavy import, only when needed

        self.settings = settings
        self.model = WhisperModel(
            settings.whisper_model,
            device=settings.whisper_device,
            compute_type=settings.whisper_compute_type,
            cpu_threads=settings.whisper_cpu_threads,
            num_workers=max(1, settings.max_sessions),  # lets sessions run in parallel
        )
        self.decode_language, self.style_prompt = STYLE[settings.output_script]
        self.candidates = settings.language_candidate_list

    def detect_language(self, audio: np.ndarray) -> str | None:
        """Most likely spoken language among the allowed candidates (e.g. hi/en)."""
        try:
            _, _, all_probs = self.model.detect_language(audio, vad_filter=True)
        except Exception:  # e.g. no speech found by VAD
            log.warning("Language detection failed", exc_info=True)
            return None
        if not self.candidates:
            return all_probs[0][0] if all_probs else None
        scores = {lang: p for lang, p in all_probs if lang in self.candidates}
        return max(scores, key=scores.get) if scores else None

    def transcribe(self, audio: np.ndarray, prompt: str, language: str | None) -> TranscribeResult:
        """One pass over the buffer. `language` is the session's locked language (auto mode only)."""
        decode_language = self.decode_language or language
        segments, info = self.model.transcribe(
            audio,
            language=decode_language,
            beam_size=self.settings.whisper_beam_size,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
            word_timestamps=True,
            initial_prompt=f"{self.style_prompt} {prompt}".strip() or None,
            condition_on_previous_text=False,
        )
        words = [Word(w.start, w.end, w.word) for seg in segments for w in (seg.words or [])]

        detected = None
        if self.decode_language is None and len(audio) >= 3 * SAMPLE_RATE:
            detected = info.language  # auto mode: lock only after enough audio
        return TranscribeResult(words=words, language=detected)


class ModelHolder:
    """Holds the single model instance and its loading state."""

    def __init__(self) -> None:
        self.stt: WhisperSTT | None = None
        self.status = "not_loaded"  # not_loaded | loading | ready | error
        self.error: str | None = None
        self._ready = asyncio.Event()

    async def load(self, settings: Settings) -> None:
        self.status = "loading"
        started = time.perf_counter()
        log.info("Loading Whisper model %r (%s, %s, output_script=%s)...", settings.whisper_model,
                 settings.whisper_device, settings.whisper_compute_type, settings.output_script)
        try:
            self.stt = await asyncio.to_thread(WhisperSTT, settings)
            self.status = "ready"
            log.info("Whisper model ready in %.1fs", time.perf_counter() - started)
        except Exception as exc:  # keep the API running even if the model fails
            self.status, self.error = "error", f"{type(exc).__name__}: {exc}"
            log.exception("Failed to load Whisper model")
        finally:
            self._ready.set()

    async def wait_ready(self, timeout: float) -> WhisperSTT | None:
        try:
            await asyncio.wait_for(self._ready.wait(), timeout)
        except asyncio.TimeoutError:
            return None
        return self.stt


model_holder = ModelHolder()
