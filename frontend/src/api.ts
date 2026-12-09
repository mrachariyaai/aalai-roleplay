// Thin typed client for the AALAI Roleplay API (unwraps the {status,data} envelope).
export type Role = "learner" | "manager" | "admin";
export interface User { id: string; email: string; name: string; role: Role; team: string; preferred_language: string }
export interface RubricItem { name: string; description: string; weight: number }
export interface Scenario {
  id: string; title: string; category: string; category_label: string; difficulty: "easy" | "medium" | "hard";
  language: string; language_label: string; description: string; learner_role: string; learner_objective: string;
  persona_name: string; persona_role: string; persona_personality: string; persona_background: string;
  persona_hidden_goals: string; opening_line: string; voice_speaker: string; voice_pace: number;
  rubric: RubricItem[]; max_turns: number; duration_minutes: number; tags: string; is_published: boolean;
  stats?: { attempts: number; best_score: number | null };
}
export interface Turn { id: number; speaker: "learner" | "persona"; text: string; mood?: string | null; audio_ms?: number | null }
export interface Criterion { name: string; weight: number; score: number; evidence: string; feedback: string }
export interface Evaluation {
  criteria: Criterion[]; overall_score: number; outcome: string; summary: string; strengths: string[];
  improvements: string[]; key_moments: { turn: number; type: string; quote: string; comment: string }[];
  better_responses: { original: string; suggested: string; why?: string }[]; next_practice: string;
}
export interface Metrics {
  talk_ratio: number; questions_asked: number; filler_count: number; filler_words: Record<string, number>;
  words_per_minute: number | null; learner_turns: number; longest_monologue_words: number;
  avg_words_per_turn: number; duration_seconds: number; hints_used: number;
}
export interface SessionData {
  id: string; scenario_id: string; status: string; language: string; persona_mood: string; hints_used: number;
  started_at: string; ended_at: string | null; overall_score: number | null; evaluation: Evaluation | null;
  metrics: Metrics | null; turns?: Turn[]; learner?: { id: string; name: string; team: string };
  scenario?: { id: string; title: string; category: string; difficulty: string; persona_name: string; persona_role: string;
    learner_role: string; learner_objective: string; max_turns: number; duration_minutes: number; voice_speaker: string; language: string };
}
export interface TurnResult {
  learner_text: string; reply: string | null; mood?: string; conversation_over?: boolean; limit_reached?: boolean;
  audios?: string[]; tts?: "sarvam" | "browser" | "none"; no_speech?: boolean; turns_used?: number;
}
export interface Meta {
  categories: Record<string, string>; languages: Record<string, string>; speakers: Record<string, string>;
  difficulties: string[]; providers: { llm: string; voice: string; model: string; live_voice?: boolean };
}

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) { super(message); }
}

const TOKEN_KEY = "aalai_token";
export const auth = {
  get token() { return localStorage.getItem(TOKEN_KEY); },
  set(t: string) { localStorage.setItem(TOKEN_KEY, t); },
  clear() { localStorage.removeItem(TOKEN_KEY); },
};

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (auth.token) headers.Authorization = `Bearer ${auth.token}`;
  let payload: BodyInit | undefined;
  if (body instanceof FormData) payload = body;
  else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
  const res = await fetch(`/api/v1${path}`, { method, headers, body: payload });
  const json = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401 && !path.startsWith("/auth/login")) { auth.clear(); location.href = "/login"; }
    const msg = json.message || (typeof json.detail === "string" ? json.detail : JSON.stringify(json.detail ?? "Request failed"));
    throw new ApiError(res.status, json.code || "ERROR", msg);
  }
  return json.data as T;
}

export const api = {
  get: <T>(p: string) => request<T>("GET", p),
  post: <T>(p: string, b?: unknown) => request<T>("POST", p, b ?? {}),
  put: <T>(p: string, b?: unknown) => request<T>("PUT", p, b),
  patch: <T>(p: string, b?: unknown) => request<T>("PATCH", p, b),
  del: <T>(p: string) => request<T>("DELETE", p),
};
