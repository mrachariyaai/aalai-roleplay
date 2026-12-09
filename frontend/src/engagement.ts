import { api } from "./api";

export type BadgeT = { key: string; icon: string; title: string; description: string; earned: boolean; earned_at: string | null; session_id: string | null };
export type Engagement = {
  sessions: number; streak: number; longest_streak: number; practised_today: boolean; goal: number;
  week_sessions: number; week_minutes: number; week_days: string[]; week_start: string; goal_met: boolean; goal_weeks: number;
  xp: number; level: { level: number; xp_into: number; xp_needed: number }; badges: BadgeT[]; badge_count: number;
  leaderboard_opt_in: boolean;
};
export type LbRow = { user_id: string; name: string; team: string; is_me: boolean; xp: number; sessions: number; best_score: number | null; streak: number; badges: number; rank: number };
export type Leaderboard = { period: string; scope: string; team: string; opted_in: boolean; rows: LbRow[]; me: LbRow | null };
export type Standing = { user_id: string; name: string; team: string; value: number | null; sessions: number; reached: boolean; rank: number | null };
export type ChallengeT = {
  id: string; title: string; description: string; metric: "sessions" | "xp" | "best_score" | "avg_score"; metric_label: string;
  target: number | null; scenario_id: string | null; scenario_title: string | null; category: string | null; category_label: string | null;
  team: string | null; starts_at: string; ends_at: string; status: "upcoming" | "live" | "ended"; participants: number;
  joined: boolean; me: Standing | null; leader: Standing | null; can_edit: boolean; standings?: Standing[];
};
export type TeamRow = { user_id: string; name: string; team: string; streak: number; longest_streak: number; goal: number; week_sessions: number; goal_met: boolean; badges: number; last_active: string | null; days_inactive: number | null };

export const getEngagement = () => api.get<Engagement>("/engagement/me");
