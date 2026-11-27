"""SQLAlchemy ORM models for businesses, POIs, sessions, shipments, and outbox events."""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class BusinessProfile(Base):
    __tablename__ = "business_profiles"

    business_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    business_name: Mapped[str] = mapped_column(String(200))
    owner_name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(32))
    address_line: Mapped[str] = mapped_column(String(300))
    village_or_town: Mapped[str] = mapped_column(String(120))
    mandal: Mapped[str] = mapped_column(String(120))
    district: Mapped[str] = mapped_column(String(120))
    state: Mapped[str] = mapped_column(String(80), default="Andhra Pradesh")
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    is_remote_off_road: Mapped[bool] = mapped_column(Boolean, default=True)
    max_vehicle_access: Mapped[str] = mapped_column(String(32), default="two_wheeler")
    preferred_landmark_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    usual_product_type: Mapped[str] = mapped_column(String(120), default="wooden_furniture")


class LandmarkPOI(Base):
    __tablename__ = "landmark_pois"

    option_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    mode: Mapped[str] = mapped_column(String(32))  # landmark_handoff | rtc_bus_cargo | micro_hub | india_post
    max_vehicle_access: Mapped[str] = mapped_column(String(32))  # two_wheeler | auto_or_mini_truck | large_truck
    mandal: Mapped[str] = mapped_column(String(120))
    district: Mapped[str] = mapped_column(String(120))
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    handoff_type: Mapped[str] = mapped_column(String(64), default="roadside_handoff")
    lead_time_minutes: Mapped[int] = mapped_column(Integer, default=20)
    contact_phone: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    operating_hours: Mapped[str] = mapped_column(String(64), default="06:00-21:00")


class AgentSession(Base):
    __tablename__ = "agent_sessions"

    session_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    business_id: Mapped[str] = mapped_column(String(64))
    preferred_language: Mapped[str] = mapped_column(String(16), default="en")
    clarification_turn: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="active")  # active | needs_clarification | validated | fallback_to_form
    extracted_state: Mapped[dict] = mapped_column(JSON, default=dict)
    conversation_history: Mapped[list] = mapped_column(JSON, default=list)
    shipment_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"
    __table_args__ = (UniqueConstraint("session_id", "client_request_id", name="uq_session_client_req"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(128), index=True)
    client_request_id: Mapped[str] = mapped_column(String(128), index=True)
    endpoint: Mapped[str] = mapped_column(String(64))
    response_payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ShipmentRecord(Base):
    __tablename__ = "shipments"

    shipment_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(128), index=True)
    business_id: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(32), default="validated")
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EventOutbox(Base):
    __tablename__ = "event_outbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    aggregate_id: Mapped[str] = mapped_column(String(64), index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(32), default="queued")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
