"""Strict Pydantic v2 schemas for Agent 1 inputs, outputs, and validated shipment records."""

from datetime import datetime
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, field_validator


VehicleAccess = Literal["two_wheeler", "auto_or_mini_truck", "large_truck"]
FirstMileMode = Literal["landmark_handoff", "rtc_bus_cargo", "micro_hub", "india_post"]
InputMode = Literal["voice", "chat", "form"]
LanguageCode = Literal["en", "te", "te-en"]


class Coordinates(BaseModel):
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)


class DeviceGPS(BaseModel):
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)
    accuracy_meters: float = Field(default=25.0, ge=0)
    is_at_pickup_location: bool = True


class FormDataPayload(BaseModel):
    product_type: Optional[str] = None
    quantity: Optional[float] = Field(default=None, gt=0)
    unit: Optional[str] = None
    weight_kg: Optional[float] = Field(default=None, gt=0)
    volume_cft: Optional[float] = Field(default=None, gt=0)
    pickup_address: Optional[str] = None
    pickup_coords: Optional[Coordinates] = None
    destination_text: Optional[str] = None
    destination_coords: Optional[Coordinates] = None
    deadline_iso: Optional[str] = None
    recipient_name: Optional[str] = None
    recipient_phone: Optional[str] = None
    notes: Optional[str] = None


class IntakeRequest(BaseModel):
    session_id: str = Field(..., min_length=1)
    client_request_id: str = Field(..., min_length=1)
    business_id: str = Field(..., min_length=1)
    preferred_language: str = Field(default="en")
    input_mode: InputMode = "chat"
    timestamp_utc: Optional[str] = None
    device_gps: Optional[DeviceGPS] = None
    raw_text: Optional[str] = None
    form_data: Optional[FormDataPayload] = None


class SelectedFirstMile(BaseModel):
    source: Literal["suggested", "custom_pin", "custom_text"]
    option_id: Optional[str] = None
    name: str = Field(..., min_length=1)
    mandal: Optional[str] = None
    district: Optional[str] = None
    coords: Optional[Coordinates] = None
    max_vehicle_access: VehicleAccess = "auto_or_mini_truck"
    handoff_type: str = "roadside_handoff"
    lead_time_minutes: int = Field(default=20, ge=0)
    contact_phone: Optional[str] = None
    driver_instructions: Optional[str] = None


class ClarifyRequest(BaseModel):
    session_id: str = Field(..., min_length=1)
    client_request_id: str = Field(..., min_length=1)
    reply_text: Optional[str] = None
    confirmed_fields: Optional[dict[str, Any]] = None
    selected_first_mile: Optional[SelectedFirstMile] = None


class FirstMileOption(BaseModel):
    option_id: str
    name: str
    mode: FirstMileMode
    distance_km: float
    max_vehicle_access: VehicleAccess
    mandal: str
    district: str
    coords: Coordinates
    handoff_type: str
    lead_time_minutes: int
    contact_phone: Optional[str] = None


class ExcludedMode(BaseModel):
    mode: FirstMileMode
    reason: str


class CargoSpecs(BaseModel):
    product_type: str
    quantity: float = Field(..., gt=0)
    unit: str = "pieces"
    weight_kg: float = Field(..., gt=0)
    volume_cft: float = Field(..., gt=0)
    estimation_source: Literal["lookup_table", "user_provided", "llm_estimate"] = "lookup_table"


class LocationEndpoint(BaseModel):
    raw_text: str
    resolved_name: str
    village_or_town: Optional[str] = None
    mandal: Optional[str] = None
    district: Optional[str] = None
    state: str = "Andhra Pradesh"
    coords: Coordinates
    is_remote_off_road: bool = False
    max_vehicle_access: VehicleAccess = "large_truck"


class ValidatedShipmentPayload(BaseModel):
    """Strict Pydantic v2 exit gate for Agent 1 -> Agent 2 handoff."""

    shipment_id: Optional[str] = None
    session_id: str
    business_id: str
    preferred_language: str = "en"
    cargo: CargoSpecs
    pickup: LocationEndpoint
    destination: LocationEndpoint
    deadline_iso: str
    first_mile_required: bool = False
    selected_first_mile: Optional[SelectedFirstMile] = None
    recipient_name: Optional[str] = None
    recipient_phone: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("selected_first_mile")
    @classmethod
    def check_first_mile_if_remote(cls, v, info):
        pickup = info.data.get("pickup")
        if pickup and pickup.is_remote_off_road and v is None:
            raise ValueError("selected_first_mile is required when pickup is remote/off-road")
        return v

    @field_validator("deadline_iso")
    @classmethod
    def validate_iso_datetime(cls, v: str) -> str:
        try:
            datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"Invalid ISO datetime for deadline_iso: {v}") from exc
        return v


class AgentResponse(BaseModel):
    session_id: str
    status: Literal["needs_clarification", "validated", "fallback_to_form"]
    clarification_turn: int
    tool_calls_used: int = 0
    transcript: Optional[str] = None
    question: Optional[str] = None
    estimated_fields: dict[str, Any] = Field(default_factory=dict)
    first_mile_options: list[FirstMileOption] = Field(default_factory=list)
    excluded_modes: list[ExcludedMode] = Field(default_factory=list)
    allow_custom_landmark: bool = True
    shipment_id: Optional[str] = None
    shipment: Optional[ValidatedShipmentPayload] = None
    message: Optional[str] = None
