"""End-to-end WebSocket test with a fake speech model."""
import numpy as np

from app.services.streaming import TranscribeResult, Word
from app.services.stt import model_holder


class FakeSTT:
    def detect_language(self, audio):
        return "hi"

    def transcribe(self, audio, prompt, language):
        seconds = len(audio) / 16000
        words = [Word(i * 0.5, i * 0.5 + 0.4, f" w{i}") for i in range(int(seconds * 2) - 1)]
        return TranscribeResult(words, None)  # like roman mode: language comes from detect_language


def pcm(seconds: float) -> bytes:
    return (np.zeros(int(seconds * 16000)) + 100).astype("<i2").tobytes()


def test_websocket_streams_and_saves(client, monkeypatch):
    monkeypatch.setattr(model_holder, "stt", FakeSTT())
    monkeypatch.setattr(model_holder, "status", "ready")
    model_holder._ready.set()

    with client.websocket_connect("/ws/transcribe") as ws:
        assert ws.receive_json()["type"] == "ready"
        for _ in range(30):  # 3 seconds in 100 ms frames
            ws.send_bytes(pcm(0.1))
        ws.send_json({"type": "stop"})

        messages = []
        while True:
            msg = ws.receive_json()
            messages.append(msg)
            if msg["type"] == "done":
                break

    done = messages[-1]
    assert done["text"].startswith("w0 w1")
    assert done["duration_seconds"] == 3.0
    assert done["language"] == "hi"
    saved = client.get(f"/api/transcriptions/{done['id']}").json()
    assert saved["text"] == done["text"]


def test_websocket_reports_model_failure(client, monkeypatch):
    monkeypatch.setattr(model_holder, "stt", None)
    monkeypatch.setattr(model_holder, "error", "RuntimeError: boom")
    model_holder._ready.set()

    with client.websocket_connect("/ws/transcribe") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "error" and "boom" in msg["message"]
