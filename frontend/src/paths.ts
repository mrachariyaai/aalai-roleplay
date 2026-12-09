export interface PathStepP { step_id: string; position: number; scenario_id: string; title: string; category: string; difficulty: string;
  duration_minutes: number | null; min_score: number; best_score: number | null; attempts: number; session_id: string | null;
  state: "passed" | "current" | "locked" }
export interface PathProgress { steps: PathStepP[]; passed: number; total: number; percent: number; completed: boolean;
  average_score: number | null; next: PathStepP | null }
export interface LearningPath { id: string; title: string; description: string; team: string | null; pass_mark: number; is_published: boolean;
  created_by: string | null; step_count: number; minutes: number; can_edit: boolean; progress: PathProgress;
  enrollment: { status: string; due_date: string | null; started_at: string; completed_at: string | null } | null }
