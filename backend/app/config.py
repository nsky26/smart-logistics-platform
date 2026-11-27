"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Agent 1: Shipment Understanding Agent"
    app_env: str = "development"
    log_level: str = "INFO"

    # Database (defaults to SQLite for instant local dev)
    database_url: str = "sqlite:///./rural_logistics.db"

    # LLM configuration
    groq_api_key: str = ""
    groq_llm_model: str = "llama-3.3-70b-versatile"
    openai_api_key: str = ""
    gemini_api_key: str = ""
    llm_model: str = ""

    # Speech-to-Text
    mock_stt: bool = True
    whisper_model: str = "whisper-1"
    groq_whisper_model: str = "whisper-large-v3-turbo"

    # Guardrails
    max_tool_calls_per_turn: int = 5
    max_clarification_turns: int = 2
    first_mile_radius_km: float = 5.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
