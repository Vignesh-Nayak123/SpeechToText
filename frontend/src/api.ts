export const API_URL = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "") || "http://localhost:8000";
export const WS_URL = API_URL.replace(/^http/, "ws") + "/ws/transcribe";

export interface Transcription {
  id: number;
  text: string;
  language: string | null;
  duration_seconds: number | null;
  created_at: string;
  updated_at: string;
}

export interface TranscriptionPage {
  items: Transcription[];
  total: number;
  page: number;
  page_size: number;
}

export interface TranscriptionInput {
  text: string;
  language?: string | null;
  duration_seconds?: number | null;
}

export interface Health {
  status: string;
  database: string;
  model: string;
  model_status: string;
  model_error: string | null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(API_URL + path, {
      ...init,
      headers: { "Content-Type": "application/json", ...init?.headers },
    });
  } catch {
    throw new Error(`Cannot reach the server at ${API_URL}.`);
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : body.detail?.[0]?.msg ?? detail;
    } catch {
      /* not JSON */
    }
    throw new Error(`${res.status}: ${detail}`);
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}

export const api = {
  health: () => request<Health>("/health"),
  list: (page: number, pageSize: number, q: string) =>
    request<TranscriptionPage>(
      `/api/transcriptions?${new URLSearchParams({ page: String(page), page_size: String(pageSize), ...(q ? { q } : {}) })}`,
    ),
  get: (id: number) => request<Transcription>(`/api/transcriptions/${id}`),
  create: (body: TranscriptionInput) =>
    request<Transcription>("/api/transcriptions", { method: "POST", body: JSON.stringify(body) }),
  update: (id: number, body: Partial<TranscriptionInput>) =>
    request<Transcription>(`/api/transcriptions/${id}`, { method: "PUT", body: JSON.stringify(body) }),
  remove: (id: number) => request<void>(`/api/transcriptions/${id}`, { method: "DELETE" }),
  bulkDelete: (ids: number[]) =>
    request<{ deleted: number }>("/api/transcriptions/bulk-delete", { method: "POST", body: JSON.stringify({ ids }) }),
};

export function formatDate(iso: string): string {
  return new Date(iso).toLocaleString();
}

export function formatDuration(seconds: number | null): string {
  if (seconds == null) return "—";
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  return m ? `${m}m ${s}s` : `${s}s`;
}
