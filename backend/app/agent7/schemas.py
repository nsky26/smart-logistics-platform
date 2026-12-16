"""Pydantic v2 models for Agent 7: Live Vehicle Tracking & Telemetry Agent."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, field_validator


def _validate_iso(v: str) -> str:
    try:
        datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"Invalid ISO-8601 timestamp '{v}'.") from exc
    return v


class PlannedStopRef(BaseModel):
    stop_id: str
    location_name: str
    lat: float
    lng: float


class TelemetryPingRequest(BaseModel):
    model_config = {
        "json_schema_extra": {
            "example": {
                "route_id": "RTE_DEMO_01",
                "vehicle_id": "VEH_01",
                "lat": 16.4307,
                "lng": 80.5525,
                "speed_kmph": 38.0,
                "timestamp_iso": "2026-11-28T08:15:00+05:30",
            }
        }
    }

    route_id: str
    vehicle_id: str
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    speed_kmph: float = Field(default=0.0, ge=0.0)
    timestamp_iso: str
    planned_stops: list[PlannedStopRef] = Field(default_factory=list)
    deviation_threshold_km: float = Field(default=15.0, gt=0)

    @field_validator("timestamp_iso")
    @classmethod
    def check_ts(cls, v: str) -> str:
        return _validate_iso(v)


class StalenessCheckRequest(BaseModel):
    current_time_iso: str
    stale_threshold_seconds: int = Field(default=300, ge=30)

    @field_validator("current_time_iso")
    @classmethod
    def check_cur_ts(cls, v: str) -> str:
        return _validate_iso(v)


class TrackingAlertOut(BaseModel):
    alert_id: str
    alert_type: Literal["geofence_arrival", "route_deviation", "gps_signal_loss", "gps_speed_anomaly"]
    severity: Literal["info", "warning", "critical"]
    message: str
    recommended_action: Optional[str] = None


class TelemetryStatusResponse(BaseModel):
    route_id: str
    vehicle_id: str
    location_status: Literal["live", "stale", "unknown"]
    last_known_location: Optional[dict[str, Any]] = None
    nearest_stop_id: Optional[str] = None
    nearest_stop_name: Optional[str] = None
    distance_to_nearest_stop_km: Optional[float] = None
    alerts: list[TrackingAlertOut] = Field(default_factory=list)
    trigger_agent4_reoptimize: bool = False
    trigger_agent6_alert: bool = False
