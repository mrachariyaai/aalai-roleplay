import { Navigate, useParams, useSearchParams } from "react-router-dom";
import { lmsLaunch } from "../lms";

/** Entry point used by SCORM packages: remember which LMS launched us, then open the scenario briefing. */
export default function LmsLaunch() {
  const { scenarioId } = useParams();
  const [sp] = useSearchParams();
  const raw = sp.get("lms_origin") || "";
  if (scenarioId) lmsLaunch.set({ scenarioId, origin: /^https?:\/\/[^/]+$/.test(raw) ? raw : "*", student: sp.get("student") || undefined });
  return <Navigate to={`/scenario/${scenarioId}`} replace />;
}
