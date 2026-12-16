"""SQLAlchemy ORM models for Agent 3: Transporter Discovery Agent.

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


class Transporter(Base):
    __tablename__ = "transporters"

    transporter_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    operator_type: Mapped[str] = mapped_column(String(48), default="local_owner_driver")
    source_connector: Mapped[str] = mapped_column(String(64), default="platform_registry")
    phone_number: Mapped[str] = mapped_column(String(20), index=True)
    whatsapp_number: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    preferred_language: Mapped[str] = mapped_column(String(16), default="te")
    home_village_or_town: Mapped[str] = mapped_column(String(120), default="")
    home_mandal: Mapped[str] = mapped_column(String(120), default="")
    home_district: Mapped[str] = mapped_column(String(120), default="", index=True)
    home_state: Mapped[str] = mapped_column(String(120), default="Andhra Pradesh")
    base_lat: Mapped[float] = mapped_column(Float, default=0.0)
    base_lng: Mapped[float] = mapped_column(Float, default=0.0)
    service_radius_km: Mapped[float] = mapped_column(Float, default=50.0)
    corridors_served: Mapped[list] = mapped_column(JSON, default=list)
    interstate_permitted: Mapped[bool] = mapped_column(Boolean, default=False)
    gstin: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    eway_bill_ready: Mapped[bool] = mapped_column(Boolean, default=False)
    pod_capabilities: Mapped[list] = mapped_column(JSON, default=lambda: ["photo", "otp"])
    verification_status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    duplicate_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    duplicate_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    vehicles: Mapped[list["Vehicle"]] = relationship(
        back_populates="transporter",
        cascade="all, delete-orphan",
    )
    documents: Mapped[list["TransporterDocument"]] = relationship(
        back_populates="transporter",
        cascade="all, delete-orphan",
    )
    reliability: Mapped[Optional["ReliabilityMetric"]] = relationship(
        back_populates="transporter",
        uselist=False,
        cascade="all, delete-orphan",
    )


class Vehicle(Base):
    __tablename__ = "vehicles"

    vehicle_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    transporter_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("transporters.transporter_id", ondelete="CASCADE"),
        index=True,
    )
    registration_number: Mapped[str] = mapped_column(String(32), index=True)
    vehicle_type: Mapped[str] = mapped_column(String(48))
    body_type: Mapped[str] = mapped_column(String(32), default="covered")
    payload_capacity_kg: Mapped[float] = mapped_column(Float)
    volume_capacity_cft: Mapped[float] = mapped_column(Float)
    accepted_cargo_types: Mapped[list] = mapped_column(JSON, default=lambda: ["general"])
    prohibited_cargo_types: Mapped[list] = mapped_column(JSON, default=list)
    road_class_capability: Mapped[str] = mapped_column(String(32), default="rural_paved")
    max_width_meters: Mapped[float] = mapped_column(Float, default=2.1)
    monsoon_capable: Mapped[bool] = mapped_column(Boolean, default=True)
    ghat_capable: Mapped[bool] = mapped_column(Boolean, default=True)
    current_lat: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    current_lng: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_backhaul_available: Mapped[bool] = mapped_column(Boolean, default=False)
    backhaul_corridor: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    transporter: Mapped["Transporter"] = relationship(back_populates="vehicles")


class TransporterDocument(Base):
    __tablename__ = "transporter_documents"

    document_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    transporter_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("transporters.transporter_id", ondelete="CASCADE"),
        index=True,
    )
    vehicle_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("vehicles.vehicle_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    doc_type: Mapped[str] = mapped_column(String(32))
    document_number: Mapped[str] = mapped_column(String(64))
    verified_status: Mapped[str] = mapped_column(String(32), default="unverified")
    is_self_declared: Mapped[bool] = mapped_column(Boolean, default=True)
    issued_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    verified_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    transporter: Mapped["Transporter"] = relationship(back_populates="documents")


class AvailabilityRequest(Base):
    __tablename__ = "availability_requests"

    request_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    discovery_run_id: Mapped[str] = mapped_column(String(64), index=True)
    leg_id: Mapped[str] = mapped_column(String(64), default="LEG_1")
    transporter_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("transporters.transporter_id", ondelete="CASCADE"),
        index=True,
    )
    vehicle_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    channel: Mapped[str] = mapped_column(String(32))
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    status: Mapped[str] = mapped_column(String(32), default="sent")
    negotiation_round: Mapped[int] = mapped_column(Integer, default=1)
    outbound_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    responded_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class Quotation(Base):
    __tablename__ = "quotations"

    quote_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    discovery_run_id: Mapped[str] = mapped_column(String(64), index=True)
    request_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("availability_requests.request_id", ondelete="SET NULL"),
        nullable=True,
    )
    leg_id: Mapped[str] = mapped_column(String(64), default="LEG_1")
    transporter_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("transporters.transporter_id", ondelete="CASCADE"),
        index=True,
    )
    vehicle_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    source_channel: Mapped[str] = mapped_column(String(32), default="whatsapp")
    raw_reply_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    raw_language: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    parsed_quote_json: Mapped[dict] = mapped_column(JSON, default=dict)
    cost_breakdown_json: Mapped[dict] = mapped_column(JSON, default=dict)
    total_landed_cost_inr: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pickup_eta_iso: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    valid_until_iso: Mapped[str] = mapped_column(String(64))
    negotiation_round: Mapped[int] = mapped_column(Integer, default=1)
    transporter_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    is_anomalous: Mapped[bool] = mapped_column(Boolean, default=False)
    anomaly_flags: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(32), default="active", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ReliabilityMetric(Base):
    __tablename__ = "reliability_metrics"

    transporter_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("transporters.transporter_id", ondelete="CASCADE"),
        primary_key=True,
    )
    completed_trips: Mapped[int] = mapped_column(Integer, default=0)
    cancelled_trips: Mapped[int] = mapped_column(Integer, default=0)
    on_time_pickup_rate: Mapped[float] = mapped_column(Float, default=0.0)
    on_time_delivery_rate: Mapped[float] = mapped_column(Float, default=0.0)
    completion_rate: Mapped[float] = mapped_column(Float, default=0.0)
    cancellation_rate: Mapped[float] = mapped_column(Float, default=0.0)
    damage_complaint_count: Mapped[int] = mapped_column(Integer, default=0)
    avg_response_minutes: Mapped[float] = mapped_column(Float, default=0.0)
    last_cancellation_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    history_status: Mapped[str] = mapped_column(String(32), default="insufficient_history")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    transporter: Mapped["Transporter"] = relationship(back_populates="reliability")


class DiscoveryRun(Base):
    __tablename__ = "discovery_runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    request_type: Mapped[str] = mapped_column(String(32))
    reference_id: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(32), index=True)
    geo_search_level: Mapped[str] = mapped_column(String(32), default="village")
    is_multi_leg: Mapped[bool] = mapped_column(Boolean, default=False)
    escalation_required: Mapped[bool] = mapped_column(Boolean, default=False)
    escalation_reasons: Mapped[list] = mapped_column(JSON, default=list)
    masked_input_summary: Mapped[dict] = mapped_column(JSON, default=dict)
    handoff_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    audit_log: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
