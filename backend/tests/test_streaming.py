"""Tests for the local-agreement streaming logic, using fake transcribers."""
import numpy as np

from app.services.streaming import (
    SAMPLE_RATE,
    StreamingTranscriber,
    TranscribeResult,
    Word,
    common_prefix_length,
    normalize,
)


def seconds(s: float) -> np.ndarray:
    return np.zeros(int(s * SAMPLE_RATE), dtype=np.float32)


class ScriptedTranscriber:
    """Returns a fixed list of hypotheses, one per call (word texts, 0.5s each)."""

    def __init__(self, hypotheses, language="en"):
        self.hypotheses = list(hypotheses)
        self.language = language
        self.calls = 0

    def __call__(self, audio, prompt, language):
        texts = self.hypotheses[min(self.calls, len(self.hypotheses) - 1)]
        self.calls += 1
        words = [Word(i * 0.5, i * 0.5 + 0.4, " " + t) for i, t in enumerate(texts)]
        return TranscribeResult(words, self.language)


class TimelineTranscriber:
    """Simulates a speaker saying word i during [0.5*i, 0.5*i + 0.4] seconds.

    It only "hears" the audio currently in the buffer, and the last word it hears
    is unstable (misheard) on every other call, like a real model at a chunk edge.
    """

    def __init__(self):
        self.st: StreamingTranscriber | None = None
        self.calls = 0
        self.unstable = True

    def __call__(self, audio, prompt, language):
        self.calls += 1
        start, end = self.st.buffer_offset, self.st.buffer_offset + len(audio) / SAMPLE_RATE
        words = []
        i = 0
        while i * 0.5 + 0.4 <= end:
            if i * 0.5 >= start - 0.05:
                words.append(Word(i * 0.5 - start, i * 0.5 + 0.4 - start, f" w{i}"))
            i += 1
        if words and self.unstable and self.calls % 2:
            words[-1] = Word(words[-1].start, words[-1].end, words[-1].text + "x")
        return TranscribeResult(words, "en")


def test_normalize_and_prefix():
    assert normalize(' "Hello," ') == "hello"
    assert normalize("नमस्ते।") == "नमस्ते"
    a = [Word(0, 1, " Hello,"), Word(1, 2, " world")]
    b = [Word(0, 1, " hello"), Word(1, 2, " word")]
    assert common_prefix_length(a, b) == 1


def test_words_commit_only_when_two_passes_agree():
    fake = ScriptedTranscriber([
        ["hello", "wor"],
        ["hello", "world", "how"],
        ["hello", "world", "how", "are"],
    ])
    st = StreamingTranscriber(fake)

    st.insert_audio(seconds(1))
    new, pending = st.process()
    assert new == [] and [w.text for w in pending] == [" hello", " wor"]

    st.insert_audio(seconds(1))
    new, pending = st.process()
    assert [w.text for w in new] == [" hello"]
    assert [w.text for w in pending] == [" world", " how"]

    st.insert_audio(seconds(1))
    new, pending = st.process()
    assert [w.text for w in new] == [" world", " how"]
    assert [w.text for w in pending] == [" are"]

    final = st.finish()
    assert [w.text for w in final] == [" are"]
    assert st.committed_text == "hello world how are"


def test_long_session_is_complete_and_buffer_stays_bounded():
    fake = TimelineTranscriber()
    st = StreamingTranscriber(fake, window_seconds=8, max_buffer_seconds=12)
    fake.st = st

    max_buffer = 0.0
    for _ in range(300):  # 5 minutes, one pass per second
        st.insert_audio(seconds(1))
        st.process()
        max_buffer = max(max_buffer, st.buffer_seconds)
    fake.unstable = False  # the speaker has finished the last word
    st.finish()

    expected = " ".join(f"w{i}" for i in range(600))
    assert st.committed_text == expected  # nothing lost, nothing duplicated
    assert max_buffer <= 9.0              # latency stays bounded
    assert fake.calls == 301


def test_hard_cap_force_commits_when_passes_never_agree():
    class Unstable:
        calls = 0

        def __call__(self, audio, prompt, language):
            Unstable.calls += 1
            return TranscribeResult([Word(0.0, 0.5, f" noise{Unstable.calls}")], "en")

    st = StreamingTranscriber(Unstable(), window_seconds=4, max_buffer_seconds=6)
    for _ in range(30):
        st.insert_audio(seconds(1))
        st.process()
        assert st.buffer_seconds <= 7.0
    assert st.committed  # something was force-committed


def test_silence_trims_buffer():
    st = StreamingTranscriber(ScriptedTranscriber([[]]), window_seconds=5)
    for _ in range(60):
        st.insert_audio(seconds(1))
        st.process()
    assert st.buffer_seconds <= 5.0
    assert st.finish() == [] and st.committed_text == ""


def test_language_is_locked_after_first_speech():
    seen = []

    def fake(audio, prompt, language):
        seen.append(language)
        return TranscribeResult([Word(0, 0.4, " namaste")], "hi")

    st = StreamingTranscriber(fake)
    for _ in range(3):
        st.insert_audio(seconds(1))
        st.process()
    assert st.language == "hi"
    assert seen == [None, "hi", "hi"]


def test_empty_stream():
    st = StreamingTranscriber(ScriptedTranscriber([["x"]]))
    assert st.process() == ([], [])
    assert st.finish() == []
    assert st.duration == 0
