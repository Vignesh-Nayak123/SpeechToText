"""Real-time transcription of a growing audio stream ("local agreement" policy).

The idea, in short:
  * Audio arrives continuously and is appended to a buffer.
  * Every ~1s the whole buffer (at most ~8-12s) is transcribed again.
  * A word is *committed* (final) only when two consecutive passes agree on it.
    Words the passes disagree on are sent as *partial* text and may still change.
  * Audio that belongs to committed words is cut from the buffer, so each pass
    stays short and latency stays bounded, no matter how long the session is.

The class does not know about Whisper: it receives a `transcribe` function, which
makes it easy to test with a fake transcriber.
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Callable

import numpy as np

SAMPLE_RATE = 16_000


@dataclass
class Word:
    start: float  # seconds
    end: float
    text: str     # raw text as produced by the model, usually with a leading space


@dataclass
class TranscribeResult:
    words: list[Word]          # timestamps relative to the start of the audio passed in
    language: str | None = None


# transcribe(audio, prompt, language) -> TranscribeResult
TranscribeFn = Callable[[np.ndarray, str, "str | None"], TranscribeResult]


def normalize(text: str) -> str:
    """Lower-case and drop punctuation/whitespace so '"Hello,"' == 'hello'."""
    return "".join(
        ch for ch in text.lower()
        if not unicodedata.category(ch).startswith(("P", "S", "Z")) and not ch.isspace()
    )


def join_words(words: list[Word]) -> str:
    return "".join(w.text for w in words)


def common_prefix_length(a: list[Word], b: list[Word]) -> int:
    n = 0
    for wa, wb in zip(a, b):
        if normalize(wa.text) != normalize(wb.text):
            break
        n += 1
    return n


class StreamingTranscriber:
    def __init__(
        self,
        transcribe: TranscribeFn,
        *,
        window_seconds: float = 8.0,
        max_buffer_seconds: float = 12.0,
        sample_rate: int = SAMPLE_RATE,
        language: str | None = None,
    ) -> None:
        self.transcribe = transcribe
        self.window_seconds = window_seconds
        self.max_buffer_seconds = max_buffer_seconds
        self.sample_rate = sample_rate
        self.language = language            # locked after the first pass that finds speech

        self.audio = np.zeros(0, dtype=np.float32)
        self.buffer_offset = 0.0            # absolute time (s) of self.audio[0]
        self.total_samples = 0
        self.committed: list[Word] = []     # final words, absolute timestamps
        self.pending: list[Word] = []       # last unconfirmed hypothesis

    # ----- input -------------------------------------------------------------
    def insert_audio(self, chunk: np.ndarray) -> None:
        self.audio = np.concatenate([self.audio, chunk.astype(np.float32)])
        self.total_samples += len(chunk)

    @property
    def duration(self) -> float:
        """Seconds of audio received in total."""
        return self.total_samples / self.sample_rate

    @property
    def buffer_seconds(self) -> float:
        return len(self.audio) / self.sample_rate

    @property
    def committed_text(self) -> str:
        return join_words(self.committed).strip()

    # ----- one streaming step --------------------------------------------------
    def process(self) -> tuple[list[Word], list[Word]]:
        """Transcribe the buffer once. Returns (newly committed words, pending words)."""
        if self.buffer_seconds < 0.3:
            return [], self.pending

        hypothesis = self._run_model()
        agreed = common_prefix_length(self.pending, hypothesis)
        newly_committed = hypothesis[:agreed]
        self.committed.extend(newly_committed)
        self.pending = hypothesis[agreed:]

        newly_committed += self._trim_buffer()
        return newly_committed, self.pending

    def finish(self) -> list[Word]:
        """End of stream: one last pass, then commit everything that is left."""
        final_words = self._run_model() if self.buffer_seconds >= 0.3 else self.pending
        self.committed.extend(final_words)
        self.pending = []
        self.audio = np.zeros(0, dtype=np.float32)
        return final_words

    # ----- helpers -------------------------------------------------------------
    def _run_model(self) -> list[Word]:
        result = self.transcribe(self.audio, self._prompt(), self.language)
        if self.language is None and result.language and result.words:
            self.language = result.language

        words = [
            Word(w.start + self.buffer_offset, w.end + self.buffer_offset, w.text)
            for w in result.words
            if w.text.strip()
        ]
        return self._drop_already_committed(words)

    def _prompt(self) -> str:
        """The tail of the committed text gives Whisper context across trims."""
        return self.committed_text[-200:]

    def _drop_already_committed(self, words: list[Word]) -> list[Word]:
        if not self.committed:
            return words
        last_end = self.committed[-1].end
        words = [w for w in words if w.start > last_end - 0.1]
        # Timestamps are approximate: also drop a repeated tail of the committed text
        # ("... we will" + "will meet" -> "meet").
        for n in range(min(5, len(words), len(self.committed)), 0, -1):
            tail = [normalize(w.text) for w in self.committed[-n:]]
            head = [normalize(w.text) for w in words[:n]]
            if tail == head:
                return words[n:]
        return words

    def _cut_buffer_at(self, absolute_time: float) -> None:
        cut = int((absolute_time - self.buffer_offset) * self.sample_rate)
        cut = max(0, min(cut, len(self.audio)))
        self.audio = self.audio[cut:]
        self.buffer_offset += cut / self.sample_rate

    def _trim_buffer(self) -> list[Word]:
        """Keep the buffer short. Returns words force-committed by the hard cap."""
        if self.buffer_seconds <= self.window_seconds:
            return []

        # 1) Normal case: drop the audio of words that are already final.
        if self.committed and self.committed[-1].end > self.buffer_offset:
            self._cut_buffer_at(self.committed[-1].end)

        # 2) Long silence / no speech: keep only the last second.
        if not self.pending and self.buffer_seconds > self.window_seconds:
            self._cut_buffer_at(self.buffer_offset + self.buffer_seconds - 1.0)

        # 3) Hard cap (passes never agree, e.g. noisy audio): commit what we have.
        forced: list[Word] = []
        if self.buffer_seconds > self.max_buffer_seconds:
            forced, self.pending = self.pending, []
            self.committed.extend(forced)
            # The hypothesis covered the whole buffer, so only the last ~2s can hold
            # a word that is still being spoken.
            buffer_end = self.buffer_offset + self.buffer_seconds
            end = forced[-1].end if forced else buffer_end
            self._cut_buffer_at(max(end, buffer_end - 2.0))
        return forced
