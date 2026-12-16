"""Pydantic v2 models for Agent 6: Logistics Coordinator Agent."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

from app.agent4.schemas import Agent6HandoffPayload
from app.agent5.schemas import Agent6CostHandoff


DispatchStatus = Literal[
    "approved_for_dispatch",
    "dispatched",
    "hold_for_local_confirmation",
    "hold_for_budget_approval",
    "hold_for_eway_bill",
    "escalated_to_operator",
    "incident_re_routing",
]


class CoordinationRequest(BaseModel):
    """Unified coordination input from Agents 4 & 5 (plus optional operator confirmations)."""

    model_config = {
        "json_schema_extra": {
            "example": {
                "reference_id": "CONS_VJA_GNT_01",
                "cargo_value_inr": 25000.0,
                "eway_bill_number": None,
                "local_road_confirmed": True,
                "budget_override_approved": False,
                "auto_dispatch": True,
                "agent4_handoff": {
                    "route_id": "RTE_DEMO_01",
                    "reference_id": "CONS_VJA_GNT_01",
                    "status": "proposed",
                },
            }
        }
    }

    reference_id: str
    cargo_value_inr: float = Field(default=10000.0, ge=0)
    eway_bill_number: Optional[str] = None
    local_road_confirmed: bool = False
    budget_override_approved: bool = False
    auto_dispatch: bool = True
    operator_id: Optional[str] = None
    agent4_handoff: Optional[Agent6HandoffPayload] = None
    agent5_handoff: Optional[Agent6CostHandoff] = None


class OperatorApprovalRequest(BaseModel):
    operator_id: str
    local_road_confirmed: bool = True
    budget_override_approved: bool = True
    eway_bill_number: Optional[str] = None
    notes: str = "Approved by logistics coordinator"


class IncidentCoordinationRequest(BaseModel):
    dispatch_id: str
    incident_type: Literal["vehicle_breakdown", "road_closure", "transporter_cancellation", "gps_signal_loss"]
    reason: str
    reported_by: str = "agent7"
    current_lat: Optional[float] = None
    current_lng: Optional[float] = None


class CoordinationResponse(BaseModel):
    dispatch_id: str
    reference_id: str
    route_id: Optional[str] = None
    cost_run_id: Optional[str] = None
    status: DispatchStatus
    transporter_id: Optional[str] = None
    vehicle_id: Optional[str] = None
    total_landed_cost_inr: float = 0.0
    action_items: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    summary: str = ""
    next_agent_trigger: Optional[Literal["agent3", "agent4", "agent7"]] = None
