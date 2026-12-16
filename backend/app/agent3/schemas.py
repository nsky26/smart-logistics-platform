"""Pydantic v2 models for Agent 3: Transporter Discovery Agent."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, model_validator


RequestType = Literal["single_shipment", "consolidation_group", "cancellation_replacement"]
GeoLevel = Literal["village", "mandal", "town_hub", "district", "interstate"]
CostStatus = Literal["included", "excluded", "unknown"]
BodyType = Literal["open", "covered", "ventilated", "refrigerated"]
RoadClass = Literal["village_unpaved", "rural_paved", "town_hub_road", "highway_only"]
DiscoveryStatus = Literal[
    "verified_options_found",
    "no_verified_transporter_available",
    "clarification_required",
    "escalated_to_operator",
]


class GeoPoint(BaseModel):
    lat: float
    lng: float
    village_or_town: str = ""
    mandal: str = ""
    district: str = ""
    state: str = "Andhra Pradesh"
    road_class: RoadClass = "rural_paved"
    road_width_meters: Optional[float] = None
    bridge_weight_limit_kg: Optional[float] = None
    road_serviceability_confirmed: bool = True
    heavy_vehicle_restricted_hours: Optional[str] = None


class CargoRequirement(BaseModel):
    product_type: str
    category: str = "general"  # general, perishable_agri, regulated, hazmat, fragile, textile
    total_weight_kg: float = Field(gt=0)
    total_volume_cft: float = Field(gt=0)
    required_body_type: Optional[BodyType] = None
    cargo_value_inr: float = Field(default=10000.0, ge=0)
    is_regulated_or_high_value: bool = False
    handling_requirements: list[str] = Field(default_factory=list)


class InboundRawQuote(BaseModel):
    """Simulated or real-time inbound reply from a transporter (text/voice/API)."""

    transporter_id: str
    vehicle_id: Optional[str] = None
    leg_id: str = "LEG_1"
    channel: Literal["api", "transporter_app", "whatsapp", "sms", "operator_phone"] = "whatsapp"
    raw_text: str = ""
    language: str = "te"
    is_voice_transcript: bool = False
    negotiation_round: int = 1
    transporter_confirmed: bool = True
    response_minutes: float = 5.0
    quoted_at_iso: Optional[str] = None
    valid_until_iso: Optional[str] = None
    # Optional structured overrides (e.g. from API/3PL/ONDC or operator entry)
    structured_quote: Optional[dict[str, Any]] = None


class DiscoveryRequest(BaseModel):
    """Input payload from Agent 6 (Logistics Coordinator)."""

    model_config = {
        "json_schema_extra": {
            "example": {
                "request_type": "single_shipment",
                "reference_id": "SHP_DEMO_01",
                "pickup": {
                    "lat": 16.340,
                    "lng": 80.490,
                    "village_or_town": "Pedakakani",
                    "mandal": "Pedakakani",
                    "district": "Guntur",
                    "state": "Andhra Pradesh",
                    "road_class": "village_unpaved",
                },
                "destination": {
                    "lat": 16.506,
                    "lng": 80.648,
                    "village_or_town": "Vijayawada",
                    "mandal": "Vijayawada",
                    "district": "NTR",
                    "state": "Andhra Pradesh",
                    "road_class": "town_hub_road",
                },
                "cargo": {
                    "product_type": "wooden_table",
                    "category": "general",
                    "total_weight_kg": 350.0,
                    "total_volume_cft": 45.0,
                    "required_body_type": "covered",
                },
                "deadline_iso": "2026-11-28T18:00:00+05:30",
            }
        }
    }

    request_type: RequestType = "single_shipment"
    reference_id: str  # shipment_id or consolidation_id
    pickup: GeoPoint
    destination: GeoPoint
    cargo: CargoRequirement
    preferred_pickup_iso: Optional[str] = None
    deadline_iso: str
    monsoon_season: bool = False
    ghat_route: bool = False
    peak_season: bool = False
    flexible_pickup: bool = False
    allow_multi_leg: bool = True
    negotiation_enabled: bool = False
    excluded_transporter_ids: list[str] = Field(default_factory=list)
    # Optional pre-supplied inbound replies (useful for async tests/replay)
    inbound_quotes: list[InboundRawQuote] = Field(default_factory=list)
    reference_time_iso: Optional[str] = None

    @model_validator(mode="after")
    def validate_endpoints(self) -> "DiscoveryRequest":
        if self.pickup.lat == self.destination.lat and self.pickup.lng == self.destination.lng:
            raise ValueError("Pickup and destination coordinates cannot be identical.")
        return self


class CostComponent(BaseModel):
    amount_inr: float = 0.0
    status: CostStatus = "unknown"
    note: str = ""


class CostBreakdown(BaseModel):
    base_freight: CostComponent = Field(default_factory=CostComponent)
    per_km_or_fixed_charge: CostComponent = Field(default_factory=CostComponent)
    minimum_hire: CostComponent = Field(default_factory=CostComponent)
    first_last_mile: CostComponent = Field(default_factory=CostComponent)
    loading_unloading: CostComponent = Field(default_factory=CostComponent)
    tolls: CostComponent = Field(default_factory=CostComponent)
    parking: CostComponent = Field(default_factory=CostComponent)
    waiting_detention: CostComponent = Field(default_factory=CostComponent)
    transshipment_handling: CostComponent = Field(default_factory=CostComponent)
    fuel_surcharge: CostComponent = Field(default_factory=CostComponent)
    gst: CostComponent = Field(default_factory=CostComponent)
    total_known_landed_cost_inr: float = 0.0
    included_components: list[str] = Field(default_factory=list)
    excluded_components: list[str] = Field(default_factory=list)
    unknown_components: list[str] = Field(default_factory=list)


class ParsedQuote(BaseModel):
    transporter_id: str
    vehicle_id: Optional[str] = None
    leg_id: str = "LEG_1"
    vehicle_type_mentioned: Optional[str] = None
    pickup_eta_iso: Optional[str] = None
    quoted_base_price_inr: Optional[float] = None
    advance_payment_pct: Optional[float] = None
    payment_terms: str = "unknown"
    cancellation_terms: str = "unknown"
    inclusions: list[str] = Field(default_factory=list)
    exclusions: list[str] = Field(default_factory=list)
    ambiguous_fields: list[str] = Field(default_factory=list)
    clarification_message: Optional[str] = None
    preferred_language: str = "te"
    negotiation_round: int = 1
    transporter_confirmed: bool = False
    valid_until_iso: str = ""


class AnomalyReport(BaseModel):
    is_anomalous: bool = False
    flags: list[str] = Field(default_factory=list)
    requires_human_review: bool = False


class RouteLeg(BaseModel):
    leg_id: str
    sequence: int
    leg_type: Literal["direct", "first_mile_feeder", "linehaul_ptl", "last_mile_delivery"]
    origin: GeoPoint
    destination: GeoPoint
    distance_km: float
    earliest_handover_iso: Optional[str] = None
    latest_handover_iso: Optional[str] = None


class RankedTransporterOption(BaseModel):
    rank: int
    role: Literal["primary", "backup"]
    leg_id: str
    transporter_id: str
    transporter_name: str
    operator_type: str
    source_connector: str
    vehicle_id: str
    vehicle_type: str
    body_type: str
    registration_number: str
    is_backhaul: bool = False
    verification_status: str
    history_status: Literal["insufficient_history", "established"]
    reliability_score: float
    composite_score: float
    pickup_eta_iso: Optional[str] = None
    quote_id: str
    quote_valid_until_iso: str
    cost_breakdown: CostBreakdown
    total_landed_cost_inr: float
    pod_capabilities: list[str] = Field(default_factory=list)
    anomaly_report: AnomalyReport = Field(default_factory=AnomalyReport)
    warnings: list[str] = Field(default_factory=list)
    explanation: str = ""


class LegShortlist(BaseModel):
    leg: RouteLeg
    primary: Optional[RankedTransporterOption] = None
    backups: list[RankedTransporterOption] = Field(default_factory=list)
    no_verified_option: bool = False


class EscalationTicket(BaseModel):
    escalation_required: bool = False
    reasons: list[str] = Field(default_factory=list)
    summary: str = ""
    clarification_questions: list[str] = Field(default_factory=list)


class RejectedCandidate(BaseModel):
    transporter_id: str
    vehicle_id: Optional[str] = None
    stage: str
    reasons: list[str]


class Agent6DiscoveryHandoff(BaseModel):
    """Final structured JSON response emitted to Agent 6 (Logistics Coordinator)."""

    run_id: str
    request_type: RequestType
    reference_id: str
    status: DiscoveryStatus
    geo_search_level_reached: GeoLevel
    is_multi_leg: bool
    shortlists_by_leg: list[LegShortlist] = Field(default_factory=list)
    rejected_candidates: list[RejectedCandidate] = Field(default_factory=list)
    escalation: EscalationTicket = Field(default_factory=EscalationTicket)
    peak_season_adjustments: list[str] = Field(default_factory=list)
    audit_summary: list[str] = Field(default_factory=list)
    generated_at_iso: str


class InboundQuoteWebhookRequest(BaseModel):
    model_config = {
        "json_schema_extra": {
            "example": {
                "discovery_run_id": "DISC_REPLACE_WITH_RUN_ID",
                "quote": {
                    "transporter_id": "TR_RAJU_01",
                    "channel": "whatsapp",
                    "language": "te",
                    "raw_text": "Rs 1750/- repu morning, loading included",
                },
            }
        }
    }

    discovery_run_id: str
    quote: InboundRawQuote


class CancelAndReplaceRequest(BaseModel):
    discovery_run_id: str
    cancelled_transporter_id: str
    cancellation_reason: str
    original_request: DiscoveryRequest


class OperatorQuoteEntryRequest(BaseModel):
    discovery_run_id: str
    transporter_id: str
    vehicle_id: str
    leg_id: str = "LEG_1"
    quoted_base_price_inr: float = Field(gt=0)
    pickup_eta_iso: str
    inclusions: list[str] = Field(default_factory=list)
    exclusions: list[str] = Field(default_factory=list)
    operator_id: str
    notes: str = ""
