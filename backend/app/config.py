"""Runtime configuration loaded from environment variables (and an optional .env file)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader: KEY=VALUE lines, does not override already-set variables."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(Path(__file__).resolve().parent.parent / ".env")


@dataclass(frozen=True)
class Settings:
    """Typed view over environment configuration."""

    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    openai_eval_model: str = os.getenv("OPENAI_EVAL_MODEL", "") or os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    openai_image_model: str = os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-2")  # persona avatars
    openai_image_quality: str = os.getenv("OPENAI_IMAGE_QUALITY", "low")  # low | medium | high
    # OpenAI voice (used when Sarvam is not configured, or VOICE_PROVIDER=openai)
    openai_tts_model: str = os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts")
    openai_stt_model: str = os.getenv("OPENAI_STT_MODEL", "gpt-4o-transcribe")
    openai_realtime_url: str = os.getenv("OPENAI_REALTIME_URL", "wss://api.openai.com/v1/realtime")
    voice_provider_pref: str = os.getenv("VOICE_PROVIDER", "auto").strip().lower()  # auto | sarvam | openai | browser
    retention_interval_hours: float = float(os.getenv("RETENTION_INTERVAL_HOURS", "6"))  # 0 = only on demand
    app_timezone: str = os.getenv("APP_TIMEZONE", "Asia/Kolkata")  # day boundaries for streaks and weekly goals

    sarvam_api_key: str = os.getenv("SARVAM_API_KEY", "")
    sarvam_base_url: str = os.getenv("SARVAM_BASE_URL", "https://api.sarvam.ai")
    sarvam_ws_url: str = os.getenv("SARVAM_WS_URL", "wss://api.sarvam.ai")
    sarvam_stt_model: str = os.getenv("SARVAM_STT_MODEL", "saaras:v3")
    sarvam_tts_model: str = os.getenv("SARVAM_TTS_MODEL", "bulbul:v3")
    sarvam_default_speaker: str = os.getenv("SARVAM_DEFAULT_SPEAKER", "priya")
    # Streaming voice (barge-in) tuning
    live_tts_sample_rate: int = int(os.getenv("LIVE_TTS_SAMPLE_RATE", "22050"))
    live_end_of_turn_ms: int = int(os.getenv("LIVE_END_OF_TURN_MS", "700"))

    secret_key: str = os.getenv("AALAI_SECRET_KEY", "dev-insecure-secret-change-me")
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./aalai_roleplay.db")
    cors_origins: list[str] = field(
        default_factory=lambda: [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()]
    )
    seed_demo: bool = os.getenv("SEED_DEMO", "true").lower() in {"1", "true", "yes"}
    token_ttl_minutes: int = int(os.getenv("TOKEN_TTL_MINUTES", "720"))

    # Single sign-on: providers are read by services/oidc.py (SSO_PROVIDERS=...).
    # PASSWORD_LOGIN=false disables sign-up and password sign-in for everyone except admins (break-glass).
    password_login: bool = os.getenv("PASSWORD_LOGIN", "true").lower() in {"1", "true", "yes"}

    # SCIM provisioning: IdP group display names that grant roles (comma separated)
    scim_admin_groups: tuple[str, ...] = tuple(g.strip() for g in os.getenv("SCIM_ADMIN_GROUPS", "").split(",") if g.strip())
    scim_manager_groups: tuple[str, ...] = tuple(g.strip() for g in os.getenv("SCIM_MANAGER_GROUPS", "").split(",") if g.strip())
    scim_default_team: str = os.getenv("SCIM_DEFAULT_TEAM", "General")

    # Certificates & LMS
    public_base_url: str = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")  # e.g. https://roleplay.example.com
    org_name: str = os.getenv("ORG_NAME", "AALAI")
    cert_font_path: str = os.getenv("CERT_FONT_PATH", "")  # optional TTF for non-Latin learner names
    lrs_endpoint: str = os.getenv("LRS_ENDPOINT", "").rstrip("/")  # xAPI LRS, e.g. https://lrs.example.com/xapi
    lrs_username: str = os.getenv("LRS_USERNAME", "")
    lrs_password: str = os.getenv("LRS_PASSWORD", "")

    @property
    def lrs_enabled(self) -> bool:
        """True when an xAPI Learning Record Store is configured."""
        return bool(self.lrs_endpoint)

    @property
    def llm_enabled(self) -> bool:
        """True when a real OpenAI key is configured (otherwise a deterministic mock is used)."""
        return bool(self.openai_api_key)

    @property
    def voice_enabled(self) -> bool:
        """True when Sarvam STT/TTS is configured."""
        return bool(self.sarvam_api_key)

    @property
    def voice_provider(self) -> str:
        """Who listens and speaks for the persona: "sarvam", "openai", or "browser" (the browser's own speech).

        VOICE_PROVIDER=auto (default) prefers Sarvam, then OpenAI. A named provider without its key falls back to the browser.
        """
        pref = self.voice_provider_pref
        if pref in ("auto", "sarvam") and self.sarvam_api_key:
            return "sarvam"
        if pref in ("auto", "openai") and self.openai_api_key:
            return "openai"
        return "browser"

    @property
    def live_voice_enabled(self) -> bool:
        """True when hands-free live voice (streaming recognition + speech, barge-in) is available."""
        return self.voice_provider != "browser"


settings = Settings()

# Languages supported by Sarvam STT (saarika) and TTS (bulbul).
LANGUAGES: dict[str, str] = {
    "en-IN": "English (India)",
    "hi-IN": "Hindi",
    "bn-IN": "Bengali",
    "ta-IN": "Tamil",
    "te-IN": "Telugu",
    "kn-IN": "Kannada",
    "ml-IN": "Malayalam",
    "mr-IN": "Marathi",
    "gu-IN": "Gujarati",
    "pa-IN": "Punjabi",
    "od-IN": "Odia",
}

# Sarvam bulbul:v3 speakers (REST and streaming TTS).
_FEMALE = "ritu priya neha pooja simran kavya ishita shreya roopa tanya shruti suhani kavitha rupali".split()
_MALE = ("shubh aditya rahul rohan amit dev ratan varun manan sumit kabir aayan ashutosh advait anand "
         "tarun sunny mani gokul vijay mohit rehan soham").split()
SPEAKERS: dict[str, str] = {**{n: "female" for n in _FEMALE}, **{n: "male" for n in _MALE}}

# bulbul:v2 voices (older scenarios) -> closest bulbul:v3 voice.
LEGACY_SPEAKERS: dict[str, str] = {
    "anushka": "priya", "manisha": "neha", "vidya": "kavya", "arya": "ritu",
    "abhilash": "aditya", "karun": "rahul", "hitesh": "amit",
}


def resolve_speaker(name: str | None) -> str:
    """Map legacy/unknown voice names to a valid speaker for the configured TTS model."""
    n = (name or "").strip().lower()
    if settings.sarvam_tts_model.startswith("bulbul:v2"):
        return n or settings.sarvam_default_speaker
    n = LEGACY_SPEAKERS.get(n, n)
    return n if n in SPEAKERS else settings.sarvam_default_speaker
