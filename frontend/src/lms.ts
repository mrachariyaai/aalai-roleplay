// SCORM launch support: when the app runs inside an LMS package, report the scored result to it.
const KEY = "aalai_lms_launch";

export interface LmsLaunch { scenarioId: string; origin: string; student?: string }

export const lmsLaunch = {
  set(l: LmsLaunch) { sessionStorage.setItem(KEY, JSON.stringify(l)); },
  get(): LmsLaunch | null { try { return JSON.parse(sessionStorage.getItem(KEY) || "null"); } catch { return null; } },
};

/** Post the result to the SCORM launcher (only to the LMS origin it gave us, and only when embedded). */
export function reportToLms(r: { scenario_id: string; session_id: string; score: number; passed: boolean; level?: string; certificate?: string | null }) {
  const l = lmsLaunch.get();
  if (!l || l.scenarioId !== r.scenario_id || window.parent === window) return false;
  window.parent.postMessage({ type: "aalai:result", ...r }, l.origin || "*");
  return true;
}
