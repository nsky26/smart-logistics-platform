"""Configurable parameters for Agent 4: Route Optimisation Agent."""

from __future__ import annotations

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Agent4Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Routing Engines (OSRM primary + pluggable GraphHopper)
    routing_provider: str = "osrm"  # "osrm" | "graphhopper" | "offline_fallback"
    osrm_base_url: str = "http://localhost:5000"
    graphhopper_base_url: str = "http://localhost:8989"
    graphhopper_api_key: str = ""
    routing_timeout_seconds: float = 5.0
    allow_live_routing_http: bool = False  # Set True in prod when OSRM/GraphHopper is running

    # OSM Nominatim / PostGIS Geocoding
    nominatim_base_url: str = "https://nominatim.openstreetmap.org"
    allow_live_nominatim_http: bool = False

    # Redis Cache (with offline stale-data fallback)
    redis_url: str = "redis://localhost:6379/0"
    enable_redis: bool = False
    matrix_cache_ttl_seconds: int = 3600
    matrix_stale_max_seconds: int = 86400
    restriction_cache_ttl_seconds: int = 1800

    # OR-Tools VRP / VRPTW Solver
    vrp_time_limit_seconds: int = 3
    max_detour_ratio: float = 1.45  # Reject consolidation detours > 45% over direct
    default_loading_minutes_per_stop: int = 20
    default_unloading_minutes_per_stop: int = 20
    default_hub_transfer_minutes: int = 45

    # Fuel & Toll Estimation (Deterministic)
    diesel_price_inr_per_liter: float = 95.0
    petrol_price_inr_per_liter: float = 102.0
    cng_price_inr_per_kg: float = 88.0

    # GPS Signal Loss / Staleness Thresholds
    gps_stale_threshold_seconds: int = 300

    # LLM Settings (Node 7: Route Trade-Off & Uncertainty Explainer)
    enable_llm: bool = True
    groq_api_key: str = ""
    groq_llm_model: str = "llama-3.3-70b-versatile"
    openai_api_key: str = ""
    gemini_api_key: str = ""
    llm_model: str = ""


@lru_cache
def get_agent4_settings() -> Agent4Settings:
    return Agent4Settings()
