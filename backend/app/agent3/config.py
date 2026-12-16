"""Configurable parameters for Agent 3: Transporter Discovery Agent."""

from __future__ import annotations

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Agent3Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Redis & Idempotency
    redis_url: str = "redis://localhost:6379/0"
    enable_redis: bool = False
    idempotency_ttl_seconds: int = 3600
    quote_validity_minutes: int = 120
    outreach_timeout_seconds: float = 15.0

    # Hierarchical Geo Discovery Radii (km)
    radius_village_km: float = 10.0
    radius_mandal_km: float = 25.0
    radius_town_hub_km: float = 55.0
    radius_district_km: float = 110.0
    radius_interstate_km: float = 350.0
    backhaul_corridor_buffer_km: float = 30.0

    # Configurable Interstate & Tax Rules (never hardcode thresholds in business logic)
    eway_bill_threshold_inr: float = 50000.0
    gst_rate_gta_forward_pct: float = 12.0
    gst_rate_gta_rcm_pct: float = 5.0

    # Anomaly Detection Thresholds
    anomaly_low_price_ratio: float = 0.55
    anomaly_high_price_ratio: float = 1.75
    anomaly_max_advance_pct: float = 50.0

    # Stage 2 Ranking Weights (sum = 1.0)
    weight_cost: float = 0.35
    weight_eta: float = 0.20
    weight_reliability: float = 0.25
    weight_pod_capability: float = 0.10
    weight_seasonal_fit: float = 0.10

    # Cold-Start Baseline
    cold_start_baseline_score: float = 0.65
    min_trips_for_history: int = 5

    # LLM Settings
    enable_llm: bool = True
    groq_api_key: str = ""
    groq_llm_model: str = "llama-3.3-70b-versatile"
    openai_api_key: str = ""
    gemini_api_key: str = ""
    llm_model: str = ""


@lru_cache
def get_agent3_settings() -> Agent3Settings:
    return Agent3Settings()
