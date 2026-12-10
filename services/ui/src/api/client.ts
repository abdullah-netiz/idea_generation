import type {
  CompareOut,
  Idea,
  RunStatusResponse,
  StudentProfile,
  Verdict,
} from "../types/contracts";

let cachedBaseUrl: string | null = null;

export async function getApiBaseUrl(): Promise<string> {
  if (cachedBaseUrl) return cachedBaseUrl;
  try {
    const resp = await fetch("/config.json");
    if (resp.ok) {
      const cfg = (await resp.json()) as { apiBaseUrl?: string };
      cachedBaseUrl = (cfg.apiBaseUrl || "/api").replace(/\/$/, "");
      return cachedBaseUrl;
    }
  } catch {
    // fallback in unit tests or offline dev
  }
  cachedBaseUrl = "/api";
  return cachedBaseUrl;
}

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const base = await getApiBaseUrl();
  const token = localStorage.getItem("token");
  const headers = new Headers(init.headers || {});
  headers.set("Content-Type", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const resp = await fetch(`${base}${path}`, { ...init, headers });
  const text = await resp.text();
  const body = text ? JSON.parse(text) : null;
  if (!resp.ok) {
    const msg = body?.detail?.detail || body?.detail || body?.error || `HTTP ${resp.status}`;
    throw new Error(String(msg));
  }
  return body as T;
}

export const api = {
  register: (email: string, password: string) =>
    apiFetch<{ access_token: string; user_id: string; email: string }>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  login: (email: string, password: string) =>
    apiFetch<{ access_token: string; user_id: string }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  getProfile: () => apiFetch<StudentProfile>("/profile"),
  updateProfile: (profile: Omit<StudentProfile, "user_id" | "version">) =>
    apiFetch<StudentProfile>("/profile", {
      method: "PUT",
      body: JSON.stringify(profile),
    }),
  startDiscover: (niche_hint?: string) =>
    apiFetch<{ run_id: string; status: string }>("/discover", {
      method: "POST",
      body: JSON.stringify({ niche_hint: niche_hint || null }),
    }),
  startValidate: (title: string, text: string) =>
    apiFetch<{ run_id: string; idea_id?: string; status: string }>("/validate", {
      method: "POST",
      body: JSON.stringify({ title, text }),
    }),
  getRun: (runId: string) => apiFetch<RunStatusResponse>(`/runs/${runId}`),
  answerRun: (runId: string, answers: Record<string, string>) =>
    apiFetch<RunStatusResponse>(`/runs/${runId}/answer`, {
      method: "POST",
      body: JSON.stringify({ answers }),
    }),
  approveRun: (runId: string, decision: "approve" | "decline") =>
    apiFetch<RunStatusResponse>(`/runs/${runId}/approve`, {
      method: "POST",
      body: JSON.stringify({ decision }),
    }),
  whatIf: (ideaId: string, change_index: number) =>
    apiFetch<Verdict>(`/ideas/${ideaId}/whatif`, {
      method: "POST",
      body: JSON.stringify({ change_index }),
    }),
  challenge: (ideaId: string, claim: string, dimension?: string) =>
    apiFetch<Verdict>(`/ideas/${ideaId}/challenge`, {
      method: "POST",
      body: JSON.stringify({ claim, dimension }),
    }),
  listIdeas: () => apiFetch<Idea[]>("/ideas"),
  listVersions: (ideaId: string) =>
    apiFetch<{ versions: unknown[]; verdicts: Verdict[] }>(`/ideas/${ideaId}/versions`),
  compare: (a: string, b: string) =>
    apiFetch<CompareOut>(`/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`),
};
