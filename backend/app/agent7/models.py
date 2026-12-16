"""SQLAlchemy ORM models for Agent 7: Live Vehicle Tracking & Telemetry Agent."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, Float, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class VehicleTelemetryRecord(Base):
    __tablename__ = "vehicle_telemetry"

    ping_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    route_id: Mapped[str] = mapped_column(String(64), index=True)
    vehicle_id: Mapped[str] = mapped_column(String(64), index=True)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    speed_kmph: Mapped[float] = mapped_column(Float, default=0.0)
    location_status: Mapped[str] = mapped_column(String(24), default="live")
    nearest_stop_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    distance_to_nearest_stop_km: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    ping_timestamp_iso: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TrackingAlertRecord(Base):
    __tablename__ = "tracking_alerts"

    alert_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    route_id: Mapped[str] = mapped_column(String(64), index=True)
    vehicle_id: Mapped[str] = mapped_column(String(64))
    alert_type: Mapped[str] = mapped_column(String(48))  # geofence_arrival | route_deviation | gps_signal_loss
    severity: Mapped[str] = mapped_column(String(24), default="info")
    message: Mapped[str] = mapped_column(Text)
    recommended_action: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
