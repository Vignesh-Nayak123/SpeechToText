"""Convert any audio file (mp3, m4a, wav...) to 16 kHz mono PCM16 WAV.

    python scripts/make_sample_wav.py input.mp3 samples/hinglish.wav
"""
import sys
import wave

import numpy as np
from faster_whisper.audio import decode_audio  # uses PyAV, no ffmpeg binary needed

src, dst = sys.argv[1], sys.argv[2]
audio = decode_audio(src, sampling_rate=16000)
pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
with wave.open(dst, "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(16000)
    w.writeframes(pcm.tobytes())
print(f"wrote {dst}: {len(pcm) / 16000:.1f}s")
