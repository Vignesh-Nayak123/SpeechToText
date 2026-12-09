"""Stream a 16 kHz mono WAV to /ws/transcribe in real time (100 ms chunks) and
measure latency.

    python scripts/stream_wav.py samples/hinglish.wav [ws://127.0.0.1:8000/ws/transcribe]
"""
import asyncio
import json
import sys
import time
import wave

import websockets

CHUNK_MS = 100


async def main(path: str, url: str) -> None:
    with wave.open(path, "rb") as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1 and w.getsampwidth() == 2
        pcm = w.readframes(w.getnframes())
    chunk_bytes = 16000 * 2 * CHUNK_MS // 1000
    chunks = [pcm[i:i + chunk_bytes] for i in range(0, len(pcm), chunk_bytes)]
    audio_seconds = len(pcm) / 32000

    async with websockets.connect(url, max_size=None) as ws:
        ready = json.loads(await ws.recv())
        print("server:", ready)
        if ready["type"] != "ready":
            return

        t0 = time.perf_counter()
        sent_seconds = 0.0
        events = []  # (wall time, audio seconds sent so far, message)

        async def sender():
            nonlocal sent_seconds
            for i, chunk in enumerate(chunks):
                await ws.send(chunk)
                sent_seconds = (i + 1) * CHUNK_MS / 1000
                # keep real-time pace
                await asyncio.sleep(max(0.0, t0 + sent_seconds - time.perf_counter()))
            await ws.send(json.dumps({"type": "stop"}))

        async def receiver():
            async for raw in ws:
                msg = json.loads(raw)
                events.append((time.perf_counter() - t0, sent_seconds, msg))
                if msg["type"] in ("final", "error"):
                    print(f"  t={events[-1][0]:5.2f}s audio_sent={sent_seconds:5.1f}s {msg['type']}: {msg.get('text', msg.get('message'))}")
                if msg["type"] == "done":
                    return

        await asyncio.gather(sender(), receiver())

    partials = [e for e in events if e[2]["type"] == "partial" and e[2]["text"]]
    finals = [e for e in events if e[2]["type"] == "final"]
    done = events[-1][2]
    gaps = [b[0] - a[0] for a, b in zip(partials, partials[1:])]
    # Audio is sent in real time, so a word ending at audio time T was spoken at wall time T.
    # Finalization latency = when the word became final - when it was spoken.
    live_finals = [e for e in finals if e[0] <= audio_seconds]
    lags = [e[0] - e[2]["end"] for e in live_finals]

    print("\n=== result ===")
    print("transcript :", done.get("text"))
    print("language   :", done.get("language"), "| saved id:", done.get("id"))
    print(f"audio      : {audio_seconds:.1f}s")
    if partials:
        print(f"first partial text after {partials[0][0]:.2f}s of streaming")
        print(f"partial updates: {len(partials)}, mean interval {sum(gaps) / max(1, len(gaps)):.2f}s, max {max(gaps, default=0):.2f}s")
    if lags:
        print(f"finalization latency (word spoken -> committed): mean {sum(lags) / len(lags):.2f}s, "
              f"min {min(lags):.2f}s, max {max(lags):.2f}s over {len(lags)} live final events")
    print(f"stop -> done (full transcript saved): {events[-1][0] - audio_seconds:.2f}s")

if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "ws://127.0.0.1:8000/ws/transcribe"))
