import { useEffect, useState } from "react";
import { api, type Health } from "./api";
import HistoryPage from "./pages/HistoryPage";
import LivePage from "./pages/LivePage";

type Tab = "live" | "history";

const tabFromHash = (): Tab => (window.location.hash === "#/history" ? "history" : "live");

export default function App() {
  const [tab, setTab] = useState<Tab>(tabFromHash);
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState(false);

  useEffect(() => {
    const onHash = () => setTab(tabFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  // Poll /health so the user can see when the model is ready.
  useEffect(() => {
    let cancelled = false;
    const check = async () => {
      try {
        const h = await api.health();
        if (!cancelled) {
          setHealth(h);
          setHealthError(false);
        }
      } catch {
        if (!cancelled) setHealthError(true);
      }
    };
    void check();
    const id = window.setInterval(check, 10_000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, []);

  const modelLabel = healthError
    ? "Backend offline"
    : health
      ? `Model ${health.model}: ${health.model_status}`
      : "Checking backend…";
  const modelClass = healthError || health?.model_status === "error" ? "bad" : health?.model_status === "ready" ? "good" : "";

  return (
    <div className="app">
      <header className="app-header">
        <div className="brand">
          <span className="logo">🎙️</span>
          <div>
            <h1>Speech to Text</h1>
            <p>Real-time Hindi + English transcription</p>
          </div>
        </div>
        <span className={`badge ${modelClass}`} title={health?.model_error ?? undefined}>{modelLabel}</span>
      </header>

      <nav className="tabs">
        <a href="#/" className={tab === "live" ? "active" : ""}>Live transcription</a>
        <a href="#/history" className={tab === "history" ? "active" : ""}>History</a>
      </nav>

      <main>{tab === "live" ? <LivePage /> : <HistoryPage />}</main>
    </div>
  );
}
