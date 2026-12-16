"""SQLAlchemy ORM models for Agent 2 consolidation_groups and consolidation_group_shipments."""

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
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ConsolidationGroup(Base):
    __tablename__ = "consolidation_groups"

    consolidation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(32), default="pending_evaluation", index=True)
    vehicle_tier: Mapped[str] = mapped_column(String(64))
    vehicle_capacity_kg: Mapped[float] = mapped_column(Float)
    vehicle_capacity_cft: Mapped[float] = mapped_column(Float)
    total_weight_kg: Mapped[float] = mapped_column(Float, default=0.0)
    total_volume_cft: Mapped[float] = mapped_column(Float, default=0.0)
    weight_utilization_pct: Mapped[float] = mapped_column(Float, default=0.0)
    volume_utilization_pct: Mapped[float] = mapped_column(Float, default=0.0)
    corridor_label: Mapped[str] = mapped_column(String(200), default="")
    centroid_lat: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    centroid_lng: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    estimated_route_km: Mapped[float] = mapped_column(Float, default=0.0)
    detour_km: Mapped[float] = mapped_column(Float, default=0.0)
    compatibility_score: Mapped[float] = mapped_column(Float, default=0.0)
    estimated_separate_cost: Mapped[float] = mapped_column(Float, default=0.0)
    estimated_shared_cost: Mapped[float] = mapped_column(Float, default=0.0)
    estimated_savings: Mapped[float] = mapped_column(Float, default=0.0)
    dispatch_recommendation: Mapped[str] = mapped_column(String(32), default="dispatch_now")
    wait_until_iso: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    earliest_pickup_iso: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    latest_delivery_iso: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    loading_notes: Mapped[list] = mapped_column(JSON, default=list)
    explanation: Mapped[str] = mapped_column(Text, default="")
    trigger_reason: Mapped[str] = mapped_column(String(64), default="scheduled_batch")
    agent6_override: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    shipments: Mapped[list["ConsolidationGroupShipment"]] = relationship(
        back_populates="group",
        cascade="all, delete-orphan",
    )


class ConsolidationGroupShipment(Base):
    __tablename__ = "consolidation_group_shipments"
    __table_args__ = (
        UniqueConstraint("consolidation_id", "shipment_id", name="uq_cg_shipment"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    consolidation_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("consolidation_groups.consolidation_id", ondelete="CASCADE"),
        index=True,
    )
    shipment_id: Mapped[str] = mapped_column(String(64), index=True)
    business_id: Mapped[str] = mapped_column(String(64))
    pickup_lat: Mapped[float] = mapped_column(Float)
    pickup_lng: Mapped[float] = mapped_column(Float)
    destination_lat: Mapped[float] = mapped_column(Float)
    destination_lng: Mapped[float] = mapped_column(Float)
    product_type: Mapped[str] = mapped_column(String(120))
    quantity: Mapped[float] = mapped_column(Float)
    weight_kg: Mapped[float] = mapped_column(Float)
    volume_cft: Mapped[float] = mapped_column(Float)
    priority: Mapped[str] = mapped_column(String(32), default="normal")
    earliest_pickup_iso: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    latest_delivery_iso: Mapped[str] = mapped_column(String(64))
    handling_requirements: Mapped[list] = mapped_column(JSON, default=list)
    sequence_order: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="assigned")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    group: Mapped["ConsolidationGroup"] = relationship(back_populates="shipments")
