import { useEffect, useState } from "react";

export const AVATAR_MOODS = ["neutral", "skeptical", "curious", "interested", "convinced", "frustrated", "hostile"];
export const avatarUrl = (personaId: string, mood: string, v?: number) =>
  `/api/v1/personas/${personaId}/avatar/${mood}${v != null ? `?v=${v}` : ""}`;

/** The persona's face. With a library avatar it shows the picture for the current mood (cross-fading when the
 * mood changes) and animates while the persona speaks; otherwise it falls back to the initial-letter circle. */
export default function PersonaAvatar({ personaId, name, mood = "neutral", speaking = false, size = "lg", version }: {
  personaId?: string | null; name: string; mood?: string; speaking?: boolean; size?: "sm" | "lg" | "xl"; version?: number;
}) {
  const [failed, setFailed] = useState(false);
  const [shown, setShown] = useState(mood);
  const [prev, setPrev] = useState<string | null>(null);
  useEffect(() => { setFailed(false); }, [personaId, version]);
  useEffect(() => {  // preload every expression so mood changes don't flash
    if (!personaId || size !== "xl") return;
    AVATAR_MOODS.forEach((m) => { new Image().src = avatarUrl(personaId, m, version); });
  }, [personaId, size, version]);
  useEffect(() => {
    if (mood === shown) return;
    setPrev(shown); setShown(mood);
    const h = window.setTimeout(() => setPrev(null), 600);
    return () => window.clearTimeout(h);
  }, [mood]);

  if (!personaId || failed) {
    return <div className={`avatar ${size}${speaking ? " speaking" : ""}`}>{name.charAt(0)}</div>;
  }
  return (
    <div className={`avatar-img ${size}${speaking ? " speaking" : ""}`} title={name}>
      {prev && <img key={`p-${prev}`} src={avatarUrl(personaId, prev, version)} alt="" className="fade-out" />}
      <img key={shown} src={avatarUrl(personaId, shown, version)} alt={name} className={prev ? "fade-in" : ""} onError={() => setFailed(true)} />
    </div>
  );
}
