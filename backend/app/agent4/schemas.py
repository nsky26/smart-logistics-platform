"""Pydantic v2 models for Agent 4: Route Optimisation Agent."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, field_validator


def _validate_iso_datetime(value: str) -> str:
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(
            f"Invalid ISO-8601 datetime '{value}'. Expected format e.g. '2026-11-28T07:00:00+05:30'."
        ) from exc
    return value


RoadClass = Literal["nh", "sh", "district", "rural_paved", "village_unpaved", "unknown"]
RouteStrategy = Literal[
    "shortest_distance",
    "fastest_time",
    "lowest_cost",
    "best_road_accessibility",
]
RouteStatus = Literal[
    "proposed",
    "disambiguation_required",
    "infeasible",
    "approved",
    "active",
    "reoptimized",
    "diverted_breakdown",
    "completed",
    "cancelled",
]
TollInclusionStatus = Literal["included", "excluded", "unknown"]
DataFreshness = Literal["fresh", "stale", "offline_fallback"]
LocationStatus = Literal["live", "stale", "unknown"]
FuelType = Literal["diesel", "petrol", "cng", "electric", "unknown"]
TriggerType = Literal[
    "initial_optimization",
    "road_closure",
    "heavy_traffic",
    "pickup_delivery_change",
    "shipment_addition",
    "shipment_cancellation",
    "deadline_change",
    "gps_signal_loss",
    "vehicle_breakdown",
]


class LocationInput(BaseModel):
    """Flexible Indian rural/semi-urban location input from Agent 2."""

    location_id: str
    location_name: str = ""
    village_or_panchayat: str = ""
    mandal_or_taluk: str = ""
    district: str = ""
    state: str = "Andhra Pradesh"
    pin_code: Optional[str] = None
    landmark: str = ""
    local_language_description: str = ""
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lng: Optional[float] = Field(default=None, ge=-180, le=180)
    road_class: RoadClass = "unknown"
    operating_hours_start: Optional[str] = None  # e.g. "06:00"
    operating_hours_end: Optional[str] = None    # e.g. "21:00"


class DisambiguationCandidate(BaseModel):
    place_id: str
    display_name: str
    village_or_panchayat: str
    mandal_or_taluk: str
    district: str
    state: str
    pin_code: Optional[str] = None
    lat: float
    lng: float
    confidence: float = Field(ge=0.0, le=1.0)


class DisambiguationRequestItem(BaseModel):
    location_id: str
    query_text: str
    reason: Literal["ambiguous_multiple_matches", "missing_from_map"]
    candidates: list[DisambiguationCandidate] = Field(default_factory=list)
    action_required: str = "Select one candidate or drop a GPS pin (lat/lng)."


class ShipmentStopSpec(BaseModel):
    """Validated shipment from Agent 2 with pickup & delivery requirements."""

    shipment_id: str
    business_id: str = ""
    pickup_location: LocationInput
    delivery_location: LocationInput
    product_type: str = "general_cargo"
    weight_kg: float = Field(gt=0)
    volume_cft: float = Field(gt=0)
    earliest_pickup_iso: str
    latest_delivery_iso: str
    loading_minutes: Optional[int] = None
    unloading_minutes: Optional[int] = None
    priority: Literal["normal", "high", "urgent"] = "normal"

    @field_validator("earliest_pickup_iso", "latest_delivery_iso")
    @classmethod
    def check_iso_dates(cls, v: str) -> str:
        return _validate_iso_datetime(v)


class VehicleProfile(BaseModel):
    """Verified vehicle & transporter specs from Agent 3."""

    vehicle_id: str
    transporter_id: str
    transporter_name: str = ""
    vehicle_type: str = "tata_ace"  # auto_cargo, tata_ace, mini_truck, pickup_lcv, eicher_14ft, hgv_truck
    max_weight_kg: float = Field(gt=0)
    max_volume_cft: float = Field(gt=0)
    width_meters: float = Field(default=1.7, gt=0)
    height_meters: float = Field(default=2.1, gt=0)
    gross_weight_kg: Optional[float] = None
    fuel_type: FuelType = "diesel"
    mileage_km_per_unit: Optional[float] = None
    interstate_permitted: bool = False
    toll_inclusion_status: TollInclusionStatus = "unknown"
    quoted_base_price_inr: Optional[float] = None
    depot_location: LocationInput
    return_depot_location: Optional[LocationInput] = None
    is_backhaul_available: bool = False


class RouteOptimizationRequest(BaseModel):
    """Input payload to Agent 4 from Agents 2 & 3."""

    model_config = {
        "json_schema_extra": {
            "example": {
                "reference_id": "CONS_VJA_GNT_01",
                "departure_time_iso": "2026-11-28T07:00:00+05:30",
                "preferred_strategy": "best_road_accessibility",
                "monsoon_season": False,
                "festival_or_market_day": False,
                "vehicle": {
                    "vehicle_id": "VEH_01",
                    "transporter_id": "TR_RAJU_01",
                    "transporter_name": "Raju Rural Logistics",
                    "vehicle_type": "tata_ace",
                    "max_weight_kg": 1000.0,
                    "max_volume_cft": 120.0,
                    "width_meters": 1.65,
                    "height_meters": 2.0,
                    "fuel_type": "diesel",
                    "interstate_permitted": False,
                    "toll_inclusion_status": "excluded",
                    "depot_location": {
                        "location_id": "DEP_VJA",
                        "location_name": "Vijayawada Autonagar",
                        "village_or_panchayat": "Vijayawada",
                        "district": "NTR",
                        "state": "Andhra Pradesh",
                        "road_class": "nh",
                    },
                },
                "shipments": [
                    {
                        "shipment_id": "SHP_1",
                        "pickup_location": {
                            "location_id": "DEP_VJA",
                            "location_name": "Vijayawada Autonagar",
                            "village_or_panchayat": "Vijayawada",
                            "district": "NTR",
                            "state": "Andhra Pradesh",
                            "road_class": "nh",
                        },
                        "delivery_location": {
                            "location_id": "LOC_GNT",
                            "location_name": "Guntur Mirchi Yard",
                            "village_or_panchayat": "Guntur",
                            "district": "Guntur",
                            "state": "Andhra Pradesh",
                            "road_class": "nh",
                        },
                        "weight_kg": 400.0,
                        "volume_cft": 40.0,
                        "earliest_pickup_iso": "2026-11-28T07:00:00+05:30",
                        "latest_delivery_iso": "2026-11-28T13:00:00+05:30",
                    },
                    {
                        "shipment_id": "SHP_2",
                        "pickup_location": {
                            "location_id": "LOC_MGL",
                            "location_name": "Mangalagiri",
                            "village_or_panchayat": "Mangalagiri",
                            "district": "Guntur",
                            "state": "Andhra Pradesh",
                            "road_class": "sh",
                        },
                        "delivery_location": {
                            "location_id": "LOC_TNL",
                            "location_name": "Tenali Mandi",
                            "village_or_panchayat": "Tenali",
                            "district": "Guntur",
                            "state": "Andhra Pradesh",
                            "road_class": "sh",
                        },
                        "weight_kg": 350.0,
                        "volume_cft": 35.0,
                        "earliest_pickup_iso": "2026-11-28T07:30:00+05:30",
                        "latest_delivery_iso": "2026-11-28T15:00:00+05:30",
                    },
                ],
            }
        }
    }

    reference_id: str  # consolidation_id or shipment_id
    shipments: list[ShipmentStopSpec] = Field(min_length=1)
    vehicle: VehicleProfile
    departure_time_iso: str
    allow_multi_leg: bool = True
    evaluate_return_route: bool = False
    monsoon_season: bool = False
    festival_or_market_day: bool = False
    preferred_strategy: RouteStrategy = "best_road_accessibility"
    # Optional pre-injected advisories / closures for deterministic testing or live adapters
    active_road_closures: list[str] = Field(default_factory=list)
    approved_by_agent6: bool = False

    @field_validator("departure_time_iso")
    @classmethod
    def check_departure_iso(cls, v: str) -> str:
        return _validate_iso_datetime(v)


class RoadComplianceFinding(BaseModel):
    location_id: str
    location_name: str
    road_class: RoadClass
    is_accessible: Optional[bool] = None
    requires_local_confirmation: bool = False
    seasonal_status: str = "unknown"
    heavy_vehicle_restriction: Optional[str] = None
    interstate_border_note: Optional[str] = None
    recommended_action: Optional[str] = None  # e.g., "use_transfer_hub", "smaller_feeder_vehicle"
    warnings: list[str] = Field(default_factory=list)


class StopBreakdown(BaseModel):
    stop_id: str
    stop_sequence: int
    stop_type: Literal[
        "depot_start",
        "pickup",
        "delivery",
        "collection_hub",
        "regional_hub",
        "transfer_hub",
        "return_depot",
    ]
    shipment_id: Optional[str] = None
    location_id: str
    location_name: str
    lat: float
    lng: float
    road_class: RoadClass = "unknown"
    requires_local_confirmation: bool = False
    earliest_window_iso: Optional[str] = None
    latest_window_iso: Optional[str] = None
    estimated_arrival_iso: str
    estimated_departure_iso: str
    driving_minutes_from_prev: float = 0.0
    operational_minutes: float = 0.0
    distance_from_prev_km: float = 0.0
    weight_delta_kg: float = 0.0
    volume_delta_cft: float = 0.0
    remaining_weight_cap_kg: float
    remaining_volume_cap_cft: float
    status: str = "planned"


class FuelEstimate(BaseModel):
    measurement_status: Literal["estimated"] = "estimated"
    fuel_type: FuelType = "diesel"
    estimated_liters_or_kg: Optional[float] = None
    estimated_fuel_cost_inr: Optional[float] = None
    calculation_basis: str = ""


class TollAndFeeEstimate(BaseModel):
    measurement_status: Literal["estimated", "unknown"] = "estimated"
    toll_inclusion_status: TollInclusionStatus = "unknown"
    estimated_toll_inr: Optional[float] = None
    estimated_parking_entry_inr: float = 0.0
    toll_plazas_count: int = 0
    note: str = ""


class RouteAlternative(BaseModel):
    alternative_id: str
    strategy: RouteStrategy
    rank: int
    is_multi_leg: bool = False
    stops: list[StopBreakdown] = Field(default_factory=list)
    total_distance_km: float
    estimated_driving_minutes: float
    estimated_operational_minutes: float
    estimated_total_minutes: float
    fuel_estimate: FuelEstimate
    toll_estimate: TollAndFeeEstimate
    requires_local_confirmation: bool = False
    data_freshness: DataFreshness = "fresh"
    warnings: list[str] = Field(default_factory=list)
    trade_off_summary: str = ""


class InfeasibilityAlternative(BaseModel):
    option_type: Literal[
        "smaller_feeder_vehicle",
        "larger_vehicle",
        "transfer_hub_split",
        "multi_leg_split",
        "revised_deadline",
        "drop_detour_shipment",
    ]
    description: str
    suggested_hub_name: Optional[str] = None
    suggested_vehicle_type: Optional[str] = None
    suggested_deadline_iso: Optional[str] = None


class InfeasibilityReport(BaseModel):
    is_infeasible: bool = False
    exact_reason: str = ""
    conflicting_shipment_ids: list[str] = Field(default_factory=list)
    alternatives: list[InfeasibilityAlternative] = Field(default_factory=list)


class GpsTelemetrySnapshot(BaseModel):
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lng: Optional[float] = Field(default=None, ge=-180, le=180)
    timestamp_iso: Optional[str] = None
    signal_lost: bool = False


class DynamicReoptimizeRequest(BaseModel):
    route_id: str
    trigger_type: TriggerType
    reason: str
    current_time_iso: str
    gps_snapshot: Optional[GpsTelemetrySnapshot] = None
    cancelled_shipment_ids: list[str] = Field(default_factory=list)
    added_shipments: list[ShipmentStopSpec] = Field(default_factory=list)
    closed_location_ids: list[str] = Field(default_factory=list)
    updated_deadlines: dict[str, str] = Field(default_factory=dict)  # shipment_id -> latest_delivery_iso
    traffic_delay_multiplier: float = Field(default=1.0, ge=1.0, le=5.0)
    original_request: RouteOptimizationRequest

    @field_validator("current_time_iso")
    @classmethod
    def check_current_time_iso(cls, v: str) -> str:
        return _validate_iso_datetime(v)


class ExceptionRequest(BaseModel):
    route_id: str
    exception_type: Literal["vehicle_breakdown", "emergency_diversion", "gps_signal_loss"]
    reason: str
    current_time_iso: str
    gps_snapshot: GpsTelemetrySnapshot
    original_request: RouteOptimizationRequest

    @field_validator("current_time_iso")
    @classmethod
    def check_exc_time_iso(cls, v: str) -> str:
        return _validate_iso_datetime(v)


class ReplacementVehicleRequest(BaseModel):
    """Emitted to Agent 3 on vehicle breakdown."""

    target_agent: Literal["agent3"] = "agent3"
    route_id: str
    failed_vehicle_id: str
    failed_transporter_id: str
    diversion_hub_name: str
    diversion_hub_lat: float
    diversion_hub_lng: float
    remaining_weight_kg: float
    remaining_volume_cft: float
    remaining_shipment_ids: list[str]
    urgency: Literal["urgent"] = "urgent"


class Agent5HandoffPayload(BaseModel):
    """Ranked route alternatives handed off to Agent 5 (Cost & Delivery Optimisation)."""

    target_agent: Literal["agent5"] = "agent5"
    route_id: str
    reference_id: str
    status: RouteStatus
    ranked_alternatives: list[RouteAlternative] = Field(default_factory=list)
    infeasibility: Optional[InfeasibilityReport] = None
    data_freshness: DataFreshness = "fresh"


class Agent6HandoffPayload(BaseModel):
    """Approved/recommended route or exception alert handed off to Agent 6 (Logistics Coordinator)."""

    target_agent: Literal["agent6"] = "agent6"
    route_id: str
    reference_id: str
    status: RouteStatus
    recommended_route: Optional[RouteAlternative] = None
    disambiguation_requests: list[DisambiguationRequestItem] = Field(default_factory=list)
    infeasibility: Optional[InfeasibilityReport] = None
    compliance_findings: list[RoadComplianceFinding] = Field(default_factory=list)
    replacement_vehicle_request: Optional[ReplacementVehicleRequest] = None
    location_status: LocationStatus = "unknown"
    last_known_location: Optional[dict[str, Any]] = None
    data_freshness: DataFreshness = "fresh"
    warnings: list[str] = Field(default_factory=list)
    explanation: str = ""


class RouteOptimizationResponse(BaseModel):
    route_id: str
    reference_id: str
    status: RouteStatus
    disambiguation_requests: list[DisambiguationRequestItem] = Field(default_factory=list)
    infeasibility: Optional[InfeasibilityReport] = None
    recommended_route: Optional[RouteAlternative] = None
    alternatives: list[RouteAlternative] = Field(default_factory=list)
    compliance_findings: list[RoadComplianceFinding] = Field(default_factory=list)
    replacement_vehicle_request: Optional[ReplacementVehicleRequest] = None
    location_status: LocationStatus = "unknown"
    last_known_location: Optional[dict[str, Any]] = None
    data_freshness: DataFreshness = "fresh"
    warnings: list[str] = Field(default_factory=list)
    explanation: str = ""
    agent5_handoff: Agent5HandoffPayload
    agent6_handoff: Agent6HandoffPayload


class RouteHistoryResponse(BaseModel):
    route_id: str
    reference_id: str
    status: RouteStatus
    current_distance_km: float
    estimated_total_minutes: float
    location_status: LocationStatus
    last_known_location: Optional[dict[str, Any]] = None
    revisions: list[dict[str, Any]] = Field(default_factory=list)
    history_events: list[dict[str, Any]] = Field(default_factory=list)
