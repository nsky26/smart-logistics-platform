"""SQLAlchemy ORM models for Agent 4: Route Optimisation Agent.

Mirrors `schema.sql` while remaining compatible with both PostgreSQL/PostGIS and
SQLite (used in local development and unit tests).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class RouteRecord(Base):
    __tablename__ = "routes"

    route_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    reference_id: Mapped[str] = mapped_column(String(64), index=True)
    vehicle_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    transporter_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    vehicle_type: Mapped[Optional[str]] = mapped_column(String(48), nullable=True)
    status: Mapped[str] = mapped_column(String(48), default="proposed", index=True)
    selected_strategy: Mapped[str] = mapped_column(String(48), default="best_road_accessibility")
    is_multi_leg: Mapped[bool] = mapped_column(Boolean, default=False)
    total_distance_km: Mapped[float] = mapped_column(Float, default=0.0)
    estimated_driving_minutes: Mapped[float] = mapped_column(Float, default=0.0)
    estimated_operational_minutes: Mapped[float] = mapped_column(Float, default=0.0)
    estimated_total_minutes: Mapped[float] = mapped_column(Float, default=0.0)
    estimated_fuel_liters: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    estimated_fuel_cost_inr: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    estimated_toll_inr: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    toll_inclusion_status: Mapped[str] = mapped_column(String(24), default="unknown")
    requires_local_confirmation: Mapped[bool] = mapped_column(Boolean, default=False)
    data_freshness: Mapped[str] = mapped_column(String(24), default="fresh")
    location_status: Mapped[str] = mapped_column(String(24), default="unknown")
    last_known_lat: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    last_known_lng: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    last_known_location_ts: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    alternatives_json: Mapped[list] = mapped_column(JSON, default=list)
    warnings_json: Mapped[list] = mapped_column(JSON, default=list)
    explanation: Mapped[str] = mapped_column(Text, default="")
    handoff_agent5_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    handoff_agent6_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    stops: Mapped[list["RouteStopRecord"]] = relationship(
        back_populates="route", cascade="all, delete-orphan", order_by="RouteStopRecord.stop_sequence"
    )
    revisions: Mapped[list["RouteRevisionRecord"]] = relationship(
        back_populates="route", cascade="all, delete-orphan", order_by="RouteRevisionRecord.revision_number"
    )
    history_entries: Mapped[list["RouteHistoryRecord"]] = relationship(
        back_populates="route", cascade="all, delete-orphan", order_by="RouteHistoryRecord.recorded_at"
    )


class RouteStopRecord(Base):
    __tablename__ = "route_stops"

    stop_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    route_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("routes.route_id", ondelete="CASCADE"), index=True
    )
    stop_sequence: Mapped[int] = mapped_column(Integer)
    stop_type: Mapped[str] = mapped_column(String(32))
    shipment_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    location_name: Mapped[str] = mapped_column(String(200))
    village_or_town: Mapped[str] = mapped_column(String(120), default="")
    mandal: Mapped[str] = mapped_column(String(120), default="")
    district: Mapped[str] = mapped_column(String(120), default="")
    state: Mapped[str] = mapped_column(String(120), default="Andhra Pradesh")
    pin_code: Mapped[Optional[str]] = mapped_column(String(12), nullable=True)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    road_class: Mapped[str] = mapped_column(String(32), default="rural_paved")
    requires_local_confirmation: Mapped[bool] = mapped_column(Boolean, default=False)
    earliest_window_iso: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    latest_window_iso: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    estimated_arrival_iso: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    estimated_departure_iso: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    driving_minutes_from_prev: Mapped[float] = mapped_column(Float, default=0.0)
    operational_minutes: Mapped[float] = mapped_column(Float, default=0.0)
    distance_from_prev_km: Mapped[float] = mapped_column(Float, default=0.0)
    weight_delta_kg: Mapped[float] = mapped_column(Float, default=0.0)
    volume_delta_cft: Mapped[float] = mapped_column(Float, default=0.0)
    remaining_weight_cap_kg: Mapped[float] = mapped_column(Float, default=0.0)
    remaining_volume_cap_cft: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(32), default="planned")

    route: Mapped["RouteRecord"] = relationship(back_populates="stops")


class RouteRevisionRecord(Base):
    __tablename__ = "route_revisions"

    revision_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    route_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("routes.route_id", ondelete="CASCADE"), index=True
    )
    revision_number: Mapped[int] = mapped_column(Integer)
    trigger_type: Mapped[str] = mapped_column(String(48))
    revision_reason: Mapped[str] = mapped_column(Text)
    previous_distance_km: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    revised_distance_km: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    previous_eta_minutes: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    revised_eta_minutes: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    actual_elapsed_minutes: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    deviation_minutes: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    location_status: Mapped[str] = mapped_column(String(24), default="unknown")
    snapshot_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    route: Mapped["RouteRecord"] = relationship(back_populates="revisions")


class RoadRestrictionCacheRecord(Base):
    __tablename__ = "road_restriction_cache"

    restriction_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    corridor_or_place_key: Mapped[str] = mapped_column(String(160), index=True)
    district: Mapped[str] = mapped_column(String(120), default="")
    state: Mapped[str] = mapped_column(String(120), default="Andhra Pradesh")
    lat: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    lng: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    radius_km: Mapped[float] = mapped_column(Float, default=2.0)
    road_class: Mapped[str] = mapped_column(String(32), default="rural_paved")
    max_width_meters: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    max_weight_kg: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    max_height_meters: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    heavy_vehicle_restricted_hours: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    seasonal_status: Mapped[str] = mapped_column(String(32), default="unknown")
    is_passable: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    requires_local_confirmation: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str] = mapped_column(String(64), default="local_advisory")
    notes: Mapped[str] = mapped_column(Text, default="")
    valid_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class RouteHistoryRecord(Base):
    __tablename__ = "route_history"

    history_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    route_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("routes.route_id", ondelete="CASCADE"), index=True
    )
    reference_id: Mapped[str] = mapped_column(String(64), index=True)
    event_type: Mapped[str] = mapped_column(String(48))
    estimated_distance_km: Mapped[float] = mapped_column(Float, default=0.0)
    actual_distance_km: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    estimated_duration_minutes: Mapped[float] = mapped_column(Float, default=0.0)
    actual_duration_minutes: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    deviation_minutes: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    route: Mapped["RouteRecord"] = relationship(back_populates="history_entries")
