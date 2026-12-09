// Microphone capture: getUserMedia -> AudioWorklet -> 16 kHz PCM16 chunks.

export interface MicCallbacks {
  onChunk: (pcm: ArrayBuffer) => void;
  onLevel: (rms: number) => void;
}

export class MicrophoneError extends Error {}

export class MicRecorder {
  private context?: AudioContext;
  private stream?: MediaStream;
  private node?: AudioWorkletNode;

  async start({ onChunk, onLevel }: MicCallbacks): Promise<void> {
    if (!navigator.mediaDevices?.getUserMedia) {
      throw new MicrophoneError("This browser cannot access the microphone (a secure https:// page is required).");
    }
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
    } catch (err) {
      const name = err instanceof DOMException ? err.name : "";
      if (name === "NotAllowedError" || name === "SecurityError") {
        throw new MicrophoneError("Microphone permission was denied. Allow it in the browser's address bar and try again.");
      }
      if (name === "NotFoundError") throw new MicrophoneError("No microphone was found.");
      throw new MicrophoneError(`Could not open the microphone: ${String(err)}`);
    }

    this.context = new AudioContext();
    await this.context.audioWorklet.addModule("/pcm-worklet.js");
    const source = this.context.createMediaStreamSource(this.stream);
    this.node = new AudioWorkletNode(this.context, "pcm-worklet");
    this.node.port.onmessage = (e: MessageEvent<{ pcm: ArrayBuffer; level: number }>) => {
      onChunk(e.data.pcm);
      onLevel(e.data.level);
    };
    source.connect(this.node);
  }

  async stop(): Promise<void> {
    this.node?.port.close();
    this.node?.disconnect();
    this.stream?.getTracks().forEach((t) => t.stop());
    if (this.context && this.context.state !== "closed") await this.context.close();
    this.node = undefined;
    this.stream = undefined;
    this.context = undefined;
  }
}
