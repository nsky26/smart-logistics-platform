"""Configurable parameters for Agent 5: Cost & Delivery Optimisation Agent."""

from __future__ import annotations

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Agent5Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Commercial Ranking Weights (sum = 1.0)
    weight_total_cost: float = 0.45
    weight_sla_reliability: float = 0.30
    weight_route_safety: float = 0.15
    weight_fuel_efficiency: float = 0.10

    # Risk & Penalty Parameters
    late_delivery_penalty_per_hour_inr: float = 150.0
    local_confirmation_risk_buffer_pct: float = 0.05
    default_gst_pct: float = 5.0  # GTA RCM 5% default

    # LLM Settings
    enable_llm: bool = True
    groq_api_key: str = ""
    groq_llm_model: str = "llama-3.3-70b-versatile"
    openai_api_key: str = ""
    gemini_api_key: str = ""
    llm_model: str = ""


@lru_cache
def get_agent5_settings() -> Agent5Settings:
    return Agent5Settings()
