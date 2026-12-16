"""SQLAlchemy ORM models for Agent 5: Cost & Delivery Optimisation Agent."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, Float, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CostOptimizationRecord(Base):
    __tablename__ = "cost_optimizations"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    reference_id: Mapped[str] = mapped_column(String(64), index=True)
    route_id: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(32), default="completed")
    selected_option_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    selected_strategy: Mapped[Optional[str]] = mapped_column(String(48), nullable=True)
    selected_transporter_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    total_landed_cost_inr: Mapped[float] = mapped_column(Float, default=0.0)
    estimated_savings_vs_baseline_inr: Mapped[float] = mapped_column(Float, default=0.0)
    ranked_options_json: Mapped[list] = mapped_column(JSON, default=list)
    warnings_json: Mapped[list] = mapped_column(JSON, default=list)
    explanation: Mapped[str] = mapped_column(Text, default="")
    handoff_agent6_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
