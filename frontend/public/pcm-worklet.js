// AudioWorklet: runs on the audio thread.
// Downsamples the microphone (usually 48 kHz) to 16 kHz mono, converts to PCM16
// and posts 100 ms chunks (1600 samples) plus an RMS level for the meter.
const TARGET_RATE = 16000;
const CHUNK_SAMPLES = 1600;

class PcmWorklet extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / TARGET_RATE; // e.g. 3 for 48 kHz, 2.75625 for 44.1 kHz
    this.residual = new Float32Array(0);   // input samples not yet consumed
    this.offset = 0;                       // fractional read position into residual
    this.out = new Int16Array(CHUNK_SAMPLES);
    this.outLen = 0;
    this.sumSquares = 0;
    this.levelCount = 0;
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (!channel) return true;

    const data = new Float32Array(this.residual.length + channel.length);
    data.set(this.residual);
    data.set(channel, this.residual.length);

    // Average the input samples that fall into each output sample (a simple low-pass).
    let t = this.offset;
    while (t + this.ratio <= data.length) {
      const start = Math.floor(t);
      const end = Math.max(start + 1, Math.floor(t + this.ratio));
      let sum = 0;
      for (let i = start; i < end; i++) sum += data[i];
      const sample = Math.max(-1, Math.min(1, sum / (end - start)));
      this.sumSquares += sample * sample;
      this.levelCount++;
      this.out[this.outLen++] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
      if (this.outLen === CHUNK_SAMPLES) this.flush();
      t += this.ratio;
    }
    const keep = Math.floor(t);
    this.residual = data.slice(keep);
    this.offset = t - keep;
    return true;
  }

  flush() {
    const pcm = this.out.slice(0, this.outLen).buffer;
    const level = Math.sqrt(this.sumSquares / Math.max(1, this.levelCount));
    this.port.postMessage({ pcm, level }, [pcm]);
    this.outLen = 0;
    this.sumSquares = 0;
    this.levelCount = 0;
  }
}

registerProcessor("pcm-worklet", PcmWorklet);
