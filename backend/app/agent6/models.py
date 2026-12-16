"""SQLAlchemy ORM models for Agent 6: Logistics Coordinator Agent."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DispatchOrderRecord(Base):
    __tablename__ = "dispatch_orders"

    dispatch_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    reference_id: Mapped[str] = mapped_column(String(64), index=True)
    route_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    cost_run_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    transporter_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    vehicle_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(48), default="pending_review", index=True)
    approved_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    eway_bill_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    local_road_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    total_landed_cost_inr: Mapped[float] = mapped_column(Float, default=0.0)
    action_items_json: Mapped[list] = mapped_column(JSON, default=list)
    warnings_json: Mapped[list] = mapped_column(JSON, default=list)
    summary: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    events: Mapped[list["CoordinationEventRecord"]] = relationship(
        back_populates="dispatch", cascade="all, delete-orphan", order_by="CoordinationEventRecord.created_at"
    )


class CoordinationEventRecord(Base):
    __tablename__ = "coordination_events"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dispatch_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("dispatch_orders.dispatch_id", ondelete="CASCADE"), index=True
    )
    event_type: Mapped[str] = mapped_column(String(48))
    actor: Mapped[str] = mapped_column(String(64), default="agent6")
    details: Mapped[str] = mapped_column(Text, default="")
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    dispatch: Mapped["DispatchOrderRecord"] = relationship(back_populates="events")
