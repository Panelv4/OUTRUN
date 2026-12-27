// Empty BASE = same origin. Next rewrites /api/* to the FastAPI app
// (see next.config.js), so no CORS or cross-host URL is needed.
const BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";

export async function api<T = any>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
  return res.json() as Promise<T>;
}

export const apiUrl = (path: string) => `${BASE}${path}`;

export interface Settings {
  autopilot_mode: "draft_only" | "auto_content_only" | "full_autopilot";
  paused: boolean;
  rate_limits: Record<string, number>;
  modes: string[];
  follow_up_days: number[];
  retention_pull_hours: number[];
}
