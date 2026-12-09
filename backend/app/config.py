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

    sarvam_api_key: str = os.getenv("SARVAM_API_KEY", "")
    sarvam_base_url: str = os.getenv("SARVAM_BASE_URL", "https://api.sarvam.ai")
    sarvam_stt_model: str = os.getenv("SARVAM_STT_MODEL", "saarika:v2.5")
    sarvam_tts_model: str = os.getenv("SARVAM_TTS_MODEL", "bulbul:v2")
    sarvam_default_speaker: str = os.getenv("SARVAM_DEFAULT_SPEAKER", "anushka")

    secret_key: str = os.getenv("AALAI_SECRET_KEY", "dev-insecure-secret-change-me")
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./aalai_roleplay.db")
    cors_origins: list[str] = field(
        default_factory=lambda: [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()]
    )
    seed_demo: bool = os.getenv("SEED_DEMO", "true").lower() in {"1", "true", "yes"}
    token_ttl_minutes: int = int(os.getenv("TOKEN_TTL_MINUTES", "720"))

    @property
    def llm_enabled(self) -> bool:
        """True when a real OpenAI key is configured (otherwise a deterministic mock is used)."""
        return bool(self.openai_api_key)

    @property
    def voice_enabled(self) -> bool:
        """True when Sarvam STT/TTS is configured."""
        return bool(self.sarvam_api_key)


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

# Sarvam bulbul:v2 speakers (override list via the scenario's voice_speaker field if your model differs).
SPEAKERS: dict[str, str] = {
    "anushka": "female",
    "manisha": "female",
    "vidya": "female",
    "arya": "female",
    "abhilash": "male",
    "karun": "male",
    "hitesh": "male",
}
