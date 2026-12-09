// Thin typed client for the AALAI Roleplay API (unwraps the {status,data} envelope).
export type Role = "learner" | "manager" | "admin";
export interface User { id: string; email: string; name: string; role: Role; team: string; preferred_language: string }
export interface RubricItem { name: string; description: string; weight: number; competency?: string | null }
export interface Scenario {
  id: string; title: string; category: string; category_label: string; difficulty: "easy" | "medium" | "hard";
  language: string; language_label: string; description: string; learner_role: string; learner_objective: string;
  persona_name: string; persona_role: string; persona_personality: string; persona_background: string;
  persona_hidden_goals: string; opening_line: string; voice_speaker: string; voice_pace: number;
  rubric: RubricItem[]; max_turns: number; duration_minutes: number; tags: string; is_published: boolean;
  persona_id?: string | null; avatar_version?: number | null; curveballs: string[];
  compliance?: ComplianceConfig | null;
  stats?: { attempts: number; best_score: number | null };
}
export interface ComplianceRule {
  id: string; kind: "required" | "forbidden"; text: string; phrases: string[]; severity: "critical" | "major"; within_turns: number | null;
}
export interface ComplianceConfig { framework: string; live_alerts: boolean; rules: ComplianceRule[] }
export interface ComplianceFinding {
  id: string; kind: "required" | "forbidden"; text: string; severity: "critical" | "major"; within_turns: number | null;
  status: "met" | "missed" | "ok" | "violated" | "review"; turn: number | null; quote: string; source: string | null;
  explanation: string; matched?: string; dismissed?: boolean; decision?: { action: string; by: string; reason: string; at: string };
}
export interface ComplianceResult {
  status: "pass" | "flagged" | "fail"; rules: ComplianceFinding[]; critical_failures: number; major_failures: number;
  needs_review: number; framework: string;
}
export interface ComplianceAlert { rule_id: string; text: string; phrase: string; severity: string }
export interface Turn { id: number; speaker: "learner" | "persona"; text: string; mood?: string | null; audio_ms?: number | null }
export interface Criterion { name: string; weight: number; score: number; evidence: string; feedback: string; competency?: string }
export interface Technique { name: string; how: string }
export interface DeliveryComponent { key: string; name: string; value: string | number; target: string; score: number; tip: string }
export interface Scoring {
  version: number; overall: number; level: string; passed: boolean; pass_mark: number;
  weights: Record<string, number>; breakdown: { content: number; delivery: number; outcome: number };
  outcome: string; adjustments: { reason: string; points: number }[];
}
export interface PlanItem {
  competency: string; label: string; priority: number; score: number | null; is_focus: boolean;
  what_happened: string; evidence: string; personal_tip: string; example_phrase: string;
  technique: Technique; more_techniques: Technique[]; drill: string;
  delivery_issues: { name: string; value: string | number; target: string; tip: string }[];
  practice: { retry_scenario_id: string; recommended: { id: string; title: string; difficulty: string }[] };
}
export interface Comparison {
  previous_score: number | null; overall_delta: number | null;
  breakdown_delta: Record<string, number | null>; criteria_delta: { name: string; delta: number }[];
}
export interface CompetencyStat { label: string; score: number | null; level: string; sessions: number; trend: number | null }
export interface Framework {
  weights: Record<string, number>; levels: { min: number; name: string }[]; outcome_points: Record<string, number>;
  pass_mark: number; hint_penalty: number; talk_ratio_targets: Record<string, [number, number]>;
  competencies: Record<string, { label: string; description: string; techniques: Technique[]; drill: string }>;
}
export interface Evaluation {
  criteria: Criterion[]; overall_score: number; outcome: string; summary: string; strengths: string[];
  improvements: string[]; key_moments: { turn: number; type: string; quote: string; comment: string }[];
  better_responses: { original: string; suggested: string; why?: string }[]; next_practice: string;
  // scoring v2 (absent on older reports)
  scoring?: Scoring; delivery?: { score: number; components: DeliveryComponent[] };
  competencies?: Record<string, number>; improvement_plan?: PlanItem[]; comparison?: Comparison | null;
  focus?: string | null; feedback_language?: string;
  compliance?: ComplianceResult | null;
  review?: { reviewer: string; ai_score: number; adjusted_score: number | null; reason: string; summary: string };
}
export interface Metrics {
  talk_ratio: number; questions_asked: number; filler_count: number; filler_words: Record<string, number>;
  words_per_minute: number | null; learner_turns: number; longest_monologue_words: number;
  avg_words_per_turn: number; duration_seconds: number; hints_used: number; interruptions?: number; language?: string;
}
export interface SessionData {
  id: string; scenario_id: string; status: string; language: string; persona_mood: string; hints_used: number;
  started_at: string; ended_at: string | null; overall_score: number | null; evaluation: Evaluation | null;
  metrics: Metrics | null; turns?: Turn[]; focus?: string | null; code_mix?: boolean; twist?: string | null; has_twist?: boolean;
  compliance_status?: "pass" | "flagged" | "fail" | null;
  legal_hold?: boolean; transcript_purged_at?: string | null;
  certificate?: { id: string; code: string; status: string } | null; learner?: { id: string; name: string; team: string };
  scenario?: { id: string; title: string; category: string; difficulty: string; persona_name: string; persona_role: string;
    learner_role: string; learner_objective: string; max_turns: number; duration_minutes: number; voice_speaker: string; language: string;
    persona_id?: string | null; avatar_version?: number | null; compliance?: ComplianceConfig | null };
}
export interface TurnResult {
  learner_text: string; reply: string | null; mood?: string; conversation_over?: boolean; limit_reached?: boolean;
  audios?: string[]; tts?: "sarvam" | "openai" | "browser" | "none"; no_speech?: boolean; turns_used?: number;
  compliance_alerts?: ComplianceAlert[];
}
export interface Meta {
  categories: Record<string, string>; languages: Record<string, string>; speakers: Record<string, string>;
  difficulties: string[]; providers: { llm: string; voice: string; model: string; live_voice?: boolean };
}

export interface Certificate {
  code: string; learner_name: string; scenario_title: string; category: string; score: number; level: string; pass_mark: number;
  issued_at: string; updated_at: string; status: "valid" | "revoked"; issuer: string; verify_url: string;
  id?: string; user_id?: string; scenario_id?: string; session_id?: string | null; team?: string; revoked_reason?: string;
  competencies?: Record<string, { label: string; score: number }>; action?: "issued" | "upgraded";
  kind?: "scenario" | "path"; path_id?: string | null;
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
  /** Authenticated file download (PDF, CSV, ZIP) saved via a temporary link. */
  download: async (p: string, filename: string) => {
    const res = await fetch(`/api/v1${p}`, { headers: auth.token ? { Authorization: `Bearer ${auth.token}` } : {} });
    if (!res.ok) {
      const j = await res.json().catch(() => ({}));
      throw new ApiError(res.status, j.code || "ERROR", j.message || "Download failed");
    }
    const url = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: filename });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  },
};
