"""WebSocket endpoint: binary PCM16 (16 kHz, mono) in, JSON transcripts out.

Client -> server:  binary frames of PCM16 little-endian audio
                   text frame {"type": "stop"} to finish the session
Server -> client:  {"type": "ready"}                     model loaded, start streaming
                   {"type": "partial", "text": ...}      unstable tail, may still change
                   {"type": "final", "text", "start", "end"}  newly committed words (append)
                   {"type": "done", "id", "text", "language", "duration_seconds"}
                   {"type": "error", "message": ...}
"""
import asyncio
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from fastapi import APIRouter, WebSocket
from starlette.concurrency import run_in_threadpool
from starlette.websockets import WebSocketState

from .config import get_settings
from .db import SessionLocal
from .models import Transcription
from .services.streaming import SAMPLE_RATE, StreamingTranscriber, Word, join_words
from .services.stt import WhisperSTT, model_holder

log = logging.getLogger(__name__)
router = APIRouter()

settings = get_settings()
# Whisper runs here, never on the event loop.
executor = ThreadPoolExecutor(max_workers=max(1, settings.max_sessions), thread_name_prefix="stt")
active_sessions = 0


def pcm16_to_float32(data: bytes) -> np.ndarray:
    data = data[: len(data) - len(data) % 2]  # ignore a dangling odd byte
    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0


def save_transcription(text: str, language: str | None, duration: float) -> int:
    with SessionLocal() as db:
        row = Transcription(text=text, language=language, duration_seconds=round(duration, 2))
        db.add(row)
        db.commit()
        return row.id


class Client:
    """Small wrapper so sending after a disconnect is a no-op instead of a crash."""

    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws
        self.connected = True

    async def send(self, **message) -> None:
        if not self.connected or self.ws.application_state != WebSocketState.CONNECTED:
            return
        try:
            await self.ws.send_text(json.dumps(message, ensure_ascii=False))
        except Exception:
            self.connected = False


@router.websocket("/ws/transcribe")
async def transcribe_ws(ws: WebSocket) -> None:
    global active_sessions
    await ws.accept()
    client = Client(ws)

    if active_sessions >= settings.max_sessions:
        await client.send(type="error", message="Server is busy (too many live sessions). Try again shortly.")
        await ws.close(code=1013)
        return

    active_sessions += 1
    log.info("Session opened (%d active)", active_sessions)
    try:
        stt = await model_holder.wait_ready(timeout=300)
        if stt is None:
            reason = model_holder.error or "model is still loading"
            await client.send(type="error", message=f"Speech model unavailable: {reason}")
            await ws.close(code=1011)
            return
        await client.send(type="ready", model=settings.whisper_model)
        session = StreamingTranscriber(
            stt.transcribe,
            window_seconds=settings.window_seconds,
            max_buffer_seconds=settings.max_buffer_seconds,
        )
        await run_session(client, session, stt)
    except Exception:
        log.exception("Unexpected error in transcription session")
        await client.send(type="error", message="Internal error during transcription.")
    finally:
        active_sessions -= 1
        log.info("Session closed (%d active)", active_sessions)
        if ws.application_state == WebSocketState.CONNECTED:
            await ws.close()


async def run_session(client: Client, session: StreamingTranscriber, stt: WhisperSTT) -> None:
    loop = asyncio.get_running_loop()
    incoming: list[np.ndarray] = []   # audio received since the last pass
    stop = asyncio.Event()
    language_job: asyncio.Future | None = None  # one background language detection per session

    def detect_language_once() -> None:
        nonlocal language_job
        if language_job is None and session.language is None and session.buffer_offset == 0:
            language_job = loop.run_in_executor(executor, stt.detect_language, session.audio.copy())

    async def receive_loop() -> None:
        try:
            while True:
                message = await client.ws.receive()
                if message["type"] == "websocket.disconnect":
                    client.connected = False
                    log.info("Client disconnected without stop")
                    return
                if message.get("bytes"):
                    incoming.append(pcm16_to_float32(message["bytes"]))
                elif message.get("text"):
                    try:
                        if json.loads(message["text"]).get("type") == "stop":
                            return
                    except (ValueError, AttributeError):
                        await client.send(type="error", message="Invalid control message.")
        except Exception:
            client.connected = False
        finally:
            stop.set()

    async def send_final(words: list[Word]) -> None:
        # start/end: position of these words in the audio stream (seconds)
        await client.send(type="final", text=join_words(words),
                          start=round(words[0].start, 2), end=round(words[-1].end, 2))

    receiver = asyncio.create_task(receive_loop())
    step_samples = int(settings.step_seconds * SAMPLE_RATE)

    # If a pass takes longer than step_seconds (slow CPU), the next pass simply
    # covers more new audio: updates get less frequent but we never fall behind.
    while not stop.is_set():
        await asyncio.sleep(0.05)
        if sum(len(c) for c in incoming) < step_samples:
            continue
        session.insert_audio(np.concatenate(incoming))
        incoming.clear()

        if session.duration > settings.max_session_seconds:
            await client.send(type="error", message="Maximum session length reached; stopping.")
            break
        if session.duration >= 5:
            detect_language_once()

        started = time.perf_counter()
        new_words, pending = await loop.run_in_executor(executor, session.process)
        log.info("pass: buffer=%.1fs took=%.2fs committed=%d", session.buffer_seconds,
                 time.perf_counter() - started, len(new_words))
        if new_words:
            await send_final(new_words)
        await client.send(type="partial", text=join_words(pending))

    receiver.cancel()

    # Flush: transcribe whatever is left and commit it.
    if incoming:
        session.insert_audio(np.concatenate(incoming))
    if session.buffer_seconds >= 1:
        detect_language_once()  # short sessions
    last_words = await loop.run_in_executor(executor, session.finish)
    if last_words:
        await send_final(last_words)
    await client.send(type="partial", text="")

    if language_job is not None:
        session.language = await language_job

    text = session.committed_text
    transcription_id = None
    if text:
        transcription_id = await run_in_threadpool(save_transcription, text, session.language, session.duration)
        log.info("Saved transcription %s (%.1fs audio, lang=%s)", transcription_id, session.duration, session.language)
    else:
        log.info("Session ended with no speech (%.1fs audio)", session.duration)

    await client.send(
        type="done",
        id=transcription_id,
        text=text,
        language=session.language,
        duration_seconds=round(session.duration, 2),
    )
