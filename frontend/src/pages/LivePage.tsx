import { useCallback, useEffect, useRef, useState } from "react";
import { WS_URL, formatDuration } from "../api";
import { MicRecorder, MicrophoneError } from "../audio/recorder";

type Status = "idle" | "connecting" | "recording" | "finishing";
type Connection = "disconnected" | "connecting" | "connected";

type ServerMessage =
  | { type: "ready"; model: string }
  | { type: "partial"; text: string }
  | { type: "final"; text: string }
  | { type: "error"; message: string }
  | { type: "done"; id: number | null; text: string; language: string | null; duration_seconds: number };

type DoneMessage = Extract<ServerMessage, { type: "done" }>;

export default function LivePage() {
  const [status, setStatus] = useState<Status>("idle");
  const [connection, setConnection] = useState<Connection>("disconnected");
  const [finalText, setFinalText] = useState("");
  const [partialText, setPartialText] = useState("");
  const [level, setLevel] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<DoneMessage | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const recorderRef = useRef<MicRecorder | null>(null);
  const pendingAudio = useRef<ArrayBuffer[]>([]); // audio captured before the server is ready
  const serverReady = useRef(false);
  const finished = useRef(false);
  const transcriptEnd = useRef<HTMLDivElement>(null);

  const stopMic = useCallback(async () => {
    await recorderRef.current?.stop();
    recorderRef.current = null;
    setLevel(0);
  }, []);

  const fail = useCallback(
    (message: string) => {
      setError((current) => current ?? message);
      setStatus("idle");
      void stopMic();
    },
    [stopMic],
  );

  const handleMessage = useCallback(
    (msg: ServerMessage) => {
      switch (msg.type) {
        case "ready":
          serverReady.current = true;
          pendingAudio.current.forEach((chunk) => wsRef.current?.send(chunk));
          pendingAudio.current = [];
          setStatus("recording");
          break;
        case "partial":
          setPartialText(msg.text);
          break;
        case "final":
          setFinalText((prev) => prev + msg.text);
          break;
        case "error":
          setError(msg.message);
          break;
        case "done":
          finished.current = true;
          setSaved(msg);
          setFinalText(msg.text);
          setPartialText("");
          setStatus("idle");
          wsRef.current?.close();
          break;
      }
    },
    [],
  );

  const start = async () => {
    setError(null);
    setSaved(null);
    setFinalText("");
    setPartialText("");
    setElapsed(0);
    serverReady.current = false;
    finished.current = false;
    pendingAudio.current = [];
    setStatus("connecting");

    // 1) Microphone first, so a permission problem is reported immediately.
    const recorder = new MicRecorder();
    recorderRef.current = recorder;
    try {
      await recorder.start({
        onChunk: (pcm) => {
          const ws = wsRef.current;
          if (serverReady.current && ws?.readyState === WebSocket.OPEN) ws.send(pcm);
          else pendingAudio.current.push(pcm);
        },
        onLevel: setLevel,
      });
    } catch (err) {
      fail(err instanceof MicrophoneError ? err.message : `Microphone error: ${String(err)}`);
      return;
    }

    // 2) Then the WebSocket.
    setConnection("connecting");
    const ws = new WebSocket(WS_URL);
    ws.binaryType = "arraybuffer";
    wsRef.current = ws;
    ws.onopen = () => setConnection("connected");
    ws.onmessage = (e) => handleMessage(JSON.parse(e.data as string) as ServerMessage);
    ws.onclose = () => {
      setConnection("disconnected");
      if (finished.current) return;
      fail(
        serverReady.current
          ? "Connection to the server was lost. The text received so far is shown below."
          : `Cannot reach the speech server at ${WS_URL}. Is the backend running?`,
      );
    };
  };

  const stop = async () => {
    await stopMic();
    setStatus("finishing");
    const ws = wsRef.current;
    if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "stop" }));
  };

  // Recording timer.
  useEffect(() => {
    if (status !== "recording") return;
    const id = window.setInterval(() => setElapsed((s) => s + 1), 1000);
    return () => window.clearInterval(id);
  }, [status]);

  // Keep the newest text in view.
  useEffect(() => {
    transcriptEnd.current?.scrollIntoView({ block: "nearest" });
  }, [finalText, partialText]);

  // Clean up if the user navigates away mid-session.
  useEffect(
    () => () => {
      finished.current = true;
      void recorderRef.current?.stop();
      wsRef.current?.close();
    },
    [],
  );

  const busy = status === "connecting" || status === "finishing";
  const recording = status === "recording";

  return (
    <section className="card live">
      <div className="live-header">
        <div className="status-row">
          <span className={`pill ${connection}`}>
            <span className="dot" /> Server: {connection}
          </span>
          <span className={`pill ${recording ? "recording" : ""}`}>
            {recording ? `● Recording ${formatDuration(elapsed)}` : status === "finishing" ? "Finishing…" : status === "connecting" ? "Starting…" : "Not recording"}
          </span>
        </div>
        <div className="meter" aria-label="Microphone level" title="Microphone level">
          <div className="meter-fill" style={{ width: `${Math.min(100, level * 400)}%` }} />
        </div>
      </div>

      <div className="controls">
        {recording ? (
          <button className="btn btn-danger btn-lg" onClick={stop}>■ Stop</button>
        ) : (
          <button className="btn btn-primary btn-lg" onClick={start} disabled={busy}>
            {busy ? (status === "finishing" ? "Saving…" : "Connecting…") : "🎙 Start"}
          </button>
        )}
        <p className="hint">Speak in Hindi, English or a mix of both. Text appears as you speak.</p>
      </div>

      {error && <div className="alert error" role="alert">{error}</div>}

      <div className="transcript" aria-live="polite">
        {finalText || partialText ? (
          <>
            <span className="final">{finalText}</span>
            <span className="partial">{partialText}</span>
          </>
        ) : (
          <span className="placeholder">{recording ? "Listening…" : "Your transcript will appear here."}</span>
        )}
        <div ref={transcriptEnd} />
      </div>

      {saved && (
        <div className="alert success">
          {saved.id
            ? `Saved as #${saved.id} · ${formatDuration(saved.duration_seconds)} · language: ${saved.language ?? "unknown"}`
            : "No speech was detected, so nothing was saved."}
        </div>
      )}
    </section>
  );
}
