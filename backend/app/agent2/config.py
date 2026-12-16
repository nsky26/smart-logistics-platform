"""Configurable parameters for Agent 2 (clustering, OR-Tools tiers, cost model, OSRM, Agent 6 webhook)."""

from __future__ import annotations

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.agent2.schemas import VehicleTier


DEFAULT_VEHICLE_TIERS: list[VehicleTier] = [
    VehicleTier(
        tier_name="mini_truck_500",
        max_weight_kg=500.0,
        max_volume_cft=60.0,
        base_cost_inr=450.0,
        per_km_cost_inr=16.0,
    ),
    VehicleTier(
        tier_name="pickup_1000",
        max_weight_kg=1000.0,
        max_volume_cft=120.0,
        base_cost_inr=700.0,
        per_km_cost_inr=22.0,
    ),
    VehicleTier(
        tier_name="truck_2500",
        max_weight_kg=2500.0,
        max_volume_cft=300.0,
        base_cost_inr=1200.0,
        per_km_cost_inr=30.0,
    ),
]


class Agent2Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # OSRM & Spatial settings
    osrm_base_url: str = "http://router.project-osrm.org"
    osrm_timeout_seconds: float = 2.5
    enable_osrm_http: bool = False  # Set True when OSRM server is available
    road_circuity_factor: float = 1.25

    # Clustering & Compatibility thresholds
    max_pickup_radius_km: float = 18.0
    max_destination_radius_km: float = 20.0
    min_compatibility_score: float = 0.45
    max_detour_ratio: float = 0.45  # Max detour / direct_route_km

    # Compatibility score weights (sum = 1.0)
    weight_pickup_proximity: float = 0.25
    weight_destination_proximity: float = 0.25
    weight_corridor_overlap: float = 0.20
    weight_detour_distance: float = 0.15
    weight_time_window_overlap: float = 0.15

    # Cost & Wait-Time evaluation
    under_utilization_threshold_pct: float = 60.0
    min_slack_hours_for_wait: float = 6.0
    wait_window_fraction: float = 0.5
    max_wait_hours: float = 8.0
    separate_base_cost_inr: float = 350.0
    separate_per_km_inr: float = 15.0

    # LLM settings (uses same keys as backend/.env, or deterministic fallback if disabled)
    enable_llm: bool = True
    groq_api_key: str = ""
    groq_llm_model: str = "llama-3.3-70b-versatile"
    openai_api_key: str = ""
    gemini_api_key: str = ""
    llm_model: str = ""

    # Agent 6 Handoff
    agent6_webhook_url: str = ""
    agent6_webhook_timeout_seconds: float = 3.0


@lru_cache
def get_agent2_settings() -> Agent2Settings:
    return Agent2Settings()
