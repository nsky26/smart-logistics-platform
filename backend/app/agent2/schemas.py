"""Pydantic v2 models for Agent 2: Shipment Consolidation Agent."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, field_validator


GroupStatus = Literal[
    "pending_evaluation",
    "proposed",
    "approved",
    "rejected",
    "assigned_for_transport",
    "cancelled",
]

ShipmentPriority = Literal["normal", "high", "urgent"]
DispatchRecommendation = Literal["dispatch_now", "wait_for_more_shipments"]
TriggerType = Literal["new_shipment", "scheduled_batch", "cancellation", "manual"]


class GeoPoint(BaseModel):
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)


class VehicleTier(BaseModel):
    tier_name: str
    max_weight_kg: float = Field(..., gt=0)
    max_volume_cft: float = Field(..., gt=0)
    base_cost_inr: float = Field(..., ge=0)
    per_km_cost_inr: float = Field(..., ge=0)


class PendingShipment(BaseModel):
    """Normalized shipment record consumed by Agent 2 from PostgreSQL."""

    shipment_id: str
    business_id: str
    pickup_coords: GeoPoint
    pickup_name: str = ""
    destination_coords: GeoPoint
    destination_name: str = ""
    product_type: str
    quantity: float = Field(..., gt=0)
    unit: str = "pieces"
    weight_kg: float = Field(..., gt=0)
    volume_cft: float = Field(..., gt=0)
    earliest_pickup_iso: str
    latest_delivery_iso: str
    handling_requirements: list[str] = Field(default_factory=list)
    priority: ShipmentPriority = "normal"
    status: str = "validated"


class CompatibilityBreakdown(BaseModel):
    pickup_proximity_score: float = Field(..., ge=0.0, le=1.0)
    destination_proximity_score: float = Field(..., ge=0.0, le=1.0)
    corridor_overlap_score: float = Field(..., ge=0.0, le=1.0)
    detour_distance_score: float = Field(..., ge=0.0, le=1.0)
    time_window_overlap_score: float = Field(..., ge=0.0, le=1.0)
    weighted_score: float = Field(..., ge=0.0, le=1.0)


class CandidateCluster(BaseModel):
    cluster_id: str
    shipment_ids: list[str]
    corridor_label: str
    compatibility: CompatibilityBreakdown
    estimated_direct_km: float = Field(..., ge=0)
    estimated_shared_km: float = Field(..., ge=0)
    detour_km: float = Field(..., ge=0)


class IncompatiblePair(BaseModel):
    shipment_a: str
    shipment_b: str
    reason: str


class SafetyEvaluationResult(BaseModel):
    """Strict JSON output from LLM Prompt 1 (Node 3)."""

    incompatible_pairs: list[IncompatiblePair] = Field(default_factory=list)
    loading_notes: list[str] = Field(default_factory=list)


class PackedGroupCandidate(BaseModel):
    """Output of Node 4 (OR-Tools) and enriched by Node 5 (Cost & Wait-Time)."""

    consolidation_id: str
    cluster_id: str
    shipment_ids: list[str]
    vehicle_tier: str
    vehicle_capacity_kg: float
    vehicle_capacity_cft: float
    total_weight_kg: float
    total_volume_cft: float
    weight_utilization_pct: float
    volume_utilization_pct: float
    corridor_label: str
    estimated_route_km: float
    detour_km: float
    compatibility_score: float
    estimated_separate_cost: float = 0.0
    estimated_shared_cost: float = 0.0
    estimated_savings: float = 0.0
    dispatch_recommendation: DispatchRecommendation = "dispatch_now"
    wait_until_iso: Optional[str] = None
    earliest_pickup_iso: Optional[str] = None
    latest_delivery_iso: Optional[str] = None
    loading_notes: list[str] = Field(default_factory=list)
    explanation: str = ""
    status: GroupStatus = "proposed"


class UngroupedShipment(BaseModel):
    shipment_id: str
    business_id: str
    product_type: str
    weight_kg: float
    volume_cft: float
    priority: ShipmentPriority = "normal"
    latest_delivery_iso: str
    dispatch_recommendation: DispatchRecommendation = "dispatch_now"
    wait_until_iso: Optional[str] = None
    reason_code: str
    reason_detail: str = ""


class ExplanationOutput(BaseModel):
    """Strict JSON output from LLM Prompt 2 (Node 6)."""

    group_explanations: dict[str, str] = Field(default_factory=dict)
    ungrouped_reasons: dict[str, str] = Field(default_factory=dict)


class ConsolidateRequest(BaseModel):
    model_config = {
        "json_schema_extra": {
            "example": {
                "trigger": "scheduled_batch",
                "shipment_ids": None,
                "agent6_override": False,
                "reference_time_iso": None,
            }
        }
    }

    trigger: TriggerType = "scheduled_batch"
    shipment_ids: Optional[list[str]] = None
    agent6_override: bool = False
    reference_time_iso: Optional[str] = None

    @field_validator("reference_time_iso")
    @classmethod
    def validate_reference_time(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v.strip() == "" or v.strip().lower() == "string":
            return None
        from datetime import datetime

        try:
            datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"Invalid ISO datetime for reference_time_iso: {v}") from exc
        return v


class RecheckRequest(BaseModel):
    model_config = {
        "json_schema_extra": {
            "example": {
                "cancelled_shipment_ids": ["SHP_001"],
                "agent6_override": False,
                "reference_time_iso": None,
            }
        }
    }

    cancelled_shipment_ids: list[str] = Field(..., min_length=1)
    agent6_override: bool = False
    reference_time_iso: Optional[str] = None

    @field_validator("reference_time_iso")
    @classmethod
    def validate_reference_time(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v.strip() == "" or v.strip().lower() == "string":
            return None
        from datetime import datetime

        try:
            datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"Invalid ISO datetime for reference_time_iso: {v}") from exc
        return v


class Agent6HandoffPayload(BaseModel):
    """Final structured payload emitted by Agent 2 to Agent 6 (Logistics Coordinator)."""

    run_id: str
    trigger: TriggerType
    generated_at_iso: str
    consolidated_groups: list[PackedGroupCandidate] = Field(default_factory=list)
    ungrouped_shipments: list[UngroupedShipment] = Field(default_factory=list)
    dissolved_group_ids: list[str] = Field(default_factory=list)
    preserved_locked_group_ids: list[str] = Field(default_factory=list)
    summary: dict[str, Any] = Field(default_factory=dict)

    @field_validator("generated_at_iso")
    @classmethod
    def validate_iso(cls, v: str) -> str:
        from datetime import datetime

        datetime.fromisoformat(v.replace("Z", "+00:00"))
        return v


class GroupDetailResponse(BaseModel):
    consolidation_id: str
    status: GroupStatus
    vehicle_tier: str
    vehicle_capacity_kg: float
    vehicle_capacity_cft: float
    total_weight_kg: float
    total_volume_cft: float
    weight_utilization_pct: float
    volume_utilization_pct: float
    corridor_label: str
    estimated_route_km: float
    detour_km: float
    compatibility_score: float
    estimated_separate_cost: float
    estimated_shared_cost: float
    estimated_savings: float
    dispatch_recommendation: DispatchRecommendation
    wait_until_iso: Optional[str] = None
    earliest_pickup_iso: Optional[str] = None
    latest_delivery_iso: Optional[str] = None
    loading_notes: list[str] = Field(default_factory=list)
    explanation: str = ""
    shipment_ids: list[str] = Field(default_factory=list)
    created_at_iso: Optional[str] = None
    updated_at_iso: Optional[str] = None
