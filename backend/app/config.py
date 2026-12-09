"""All configuration comes from environment variables (or a local .env file)."""
from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Database: PostgreSQL in production, SQLite file when unset.
    database_url: str = "sqlite:///./transcriptions.db"

    # Speech-to-text model (faster-whisper / CTranslate2).
    stt_enabled: bool = True  # tests set this to false to skip loading the model
    whisper_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    whisper_cpu_threads: int = 0  # 0 = use all cores
    whisper_beam_size: int = 1
    # How Hinglish is written (see README, "Output script"):
    #   roman      -> "Kal hum team meeting karenge"   (default, most readable)
    #   devanagari -> "कल हम team meeting करेंगे"
    #   auto       -> plain Whisper language auto-detection, no Hinglish prompt
    output_script: Literal["roman", "devanagari", "auto"] = "roman"
    # Languages the detector may choose from for the saved "language" field ("" = any).
    # "hi,en" stops Hindi from being labelled as Urdu.
    language_candidates: str = "hi,en"

    # Real-time streaming.
    max_sessions: int = 2
    step_seconds: float = 1.0      # run a transcription pass every ~1s of new audio
    window_seconds: float = 8.0    # trim committed audio once the buffer is longer than this
    max_buffer_seconds: float = 12.0  # hard cap: force-commit everything beyond this
    max_session_seconds: float = 1800.0  # 30 min per connection

    # Comma-separated list of allowed origins, or "*".
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    log_level: str = "INFO"

    @property
    def sqlalchemy_url(self) -> str:
        """Hosting providers often hand out postgres:// URLs; use the psycopg 3 driver."""
        url = self.database_url
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix):]
        return url

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def language_candidate_list(self) -> list[str]:
        return [lang.strip() for lang in self.language_candidates.split(",") if lang.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
