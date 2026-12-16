"""Pydantic v2 models for Agent 5: Cost & Delivery Optimisation Agent."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

from app.agent4.schemas import RouteAlternative


CommercialStatus = Literal[
    "completed",
    "budget_exceeded_escalated",
    "infeasible_no_options",
]


class TransporterQuoteInput(BaseModel):
    """Normalized transporter quote from Agent 3."""

    quote_id: str
    transporter_id: str
    transporter_name: str = ""
    vehicle_id: str
    vehicle_type: str
    quoted_base_price_inr: float = Field(gt=0)
    toll_inclusion_status: Literal["included", "excluded", "unknown"] = "unknown"
    loading_included: bool = True
    reliability_score: float = Field(default=0.75, ge=0.0, le=1.0)
    gst_pct: Optional[float] = None


class CostOptimizationRequest(BaseModel):
    """Input payload to Agent 5 combining Agent 3 quotes and Agent 4 route alternatives."""

    model_config = {
        "json_schema_extra": {
            "example": {
                "reference_id": "CONS_VJA_GNT_01",
                "route_id": "RTE_DEMO_01",
                "target_budget_inr": 3500.0,
                "baseline_separate_cost_inr": 4200.0,
                "sla_deadline_minutes": 360.0,
                "quotes": [
                    {
                        "quote_id": "Q_RAJU_01",
                        "transporter_id": "TR_RAJU_01",
                        "transporter_name": "Raju Rural Logistics",
                        "vehicle_id": "VEH_01",
                        "vehicle_type": "tata_ace",
                        "quoted_base_price_inr": 1800.0,
                        "toll_inclusion_status": "excluded",
                        "loading_included": True,
                        "reliability_score": 0.9,
                    }
                ],
                "route_alternatives": [],
            }
        }
    }

    reference_id: str
    route_id: str
    quotes: list[TransporterQuoteInput] = Field(min_length=1)
    route_alternatives: list[RouteAlternative] = Field(default_factory=list)
    target_budget_inr: Optional[float] = Field(default=None, gt=0)
    baseline_separate_cost_inr: Optional[float] = Field(default=None, ge=0)
    sla_deadline_minutes: Optional[float] = Field(default=None, gt=0)


class LandedCostItemized(BaseModel):
    base_freight_inr: float
    fuel_estimate_inr: float
    toll_estimate_inr: float
    parking_and_entry_inr: float
    risk_buffer_inr: float
    gst_inr: float
    total_landed_cost_inr: float
    unknown_cost_components: list[str] = Field(default_factory=list)


class CommercialOption(BaseModel):
    option_id: str
    rank: int
    quote_id: str
    transporter_id: str
    transporter_name: str
    vehicle_id: str
    vehicle_type: str
    route_alternative_id: str
    strategy: str
    total_distance_km: float
    estimated_total_minutes: float
    sla_compliant: bool
    within_budget: bool
    cost_breakdown: LandedCostItemized
    composite_score: float = Field(ge=0.0, le=1.0)
    warnings: list[str] = Field(default_factory=list)


class Agent6CostHandoff(BaseModel):
    target_agent: Literal["agent6"] = "agent6"
    run_id: str
    reference_id: str
    route_id: str
    status: CommercialStatus
    selected_option: Optional[CommercialOption] = None
    estimated_savings_vs_baseline_inr: float = 0.0
    warnings: list[str] = Field(default_factory=list)
    explanation: str = ""


class CostOptimizationResponse(BaseModel):
    run_id: str
    reference_id: str
    route_id: str
    status: CommercialStatus
    selected_option: Optional[CommercialOption] = None
    ranked_options: list[CommercialOption] = Field(default_factory=list)
    estimated_savings_vs_baseline_inr: float = 0.0
    warnings: list[str] = Field(default_factory=list)
    explanation: str = ""
    agent6_handoff: Agent6CostHandoff
