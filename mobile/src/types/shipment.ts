export type VehicleAccess = "two_wheeler" | "auto_or_mini_truck" | "large_truck";
export type FirstMileMode = "landmark_handoff" | "rtc_bus_cargo" | "micro_hub" | "india_post";
export type InputMode = "voice" | "chat" | "form";

export interface Coordinates {
  lat: number;
  lng: number;
}

export interface DeviceGPS {
  lat: number;
  lng: number;
  accuracy_meters: number;
  is_at_pickup_location: boolean;
}

export interface FormDataPayload {
  product_type?: string;
  quantity?: number;
  unit?: string;
  weight_kg?: number;
  volume_cft?: number;
  pickup_address?: string;
  destination_text?: string;
  deadline_iso?: string;
  recipient_name?: string;
  recipient_phone?: string;
  notes?: string;
}

export interface IntakeRequestPayload {
  session_id: string;
  client_request_id: string;
  business_id: string;
  preferred_language: string;
  input_mode: InputMode;
  timestamp_utc: string;
  device_gps?: DeviceGPS;
  raw_text?: string;
  form_data?: FormDataPayload;
}

export interface FirstMileOption {
  option_id: string;
  name: string;
  mode: FirstMileMode;
  distance_km: number;
  max_vehicle_access: VehicleAccess;
  mandal: string;
  district: string;
  coords: Coordinates;
  handoff_type: string;
  lead_time_minutes: number;
  contact_phone?: string;
}

export interface ExcludedMode {
  mode: FirstMileMode;
  reason: string;
}

export interface SelectedFirstMile {
  source: "suggested" | "custom_pin" | "custom_text";
  option_id?: string;
  name: string;
  mandal?: string;
  district?: string;
  coords?: Coordinates;
  max_vehicle_access: VehicleAccess;
  handoff_type: string;
  lead_time_minutes: number;
  contact_phone?: string;
  driver_instructions?: string;
}

export interface ClarifyRequestPayload {
  session_id: string;
  client_request_id: string;
  reply_text?: string;
  confirmed_fields?: Record<string, unknown>;
  selected_first_mile?: SelectedFirstMile;
}

export interface ValidatedShipment {
  shipment_id: string;
  session_id: string;
  business_id: string;
  preferred_language: string;
  cargo: {
    product_type: string;
    quantity: number;
    unit: string;
    weight_kg: number;
    volume_cft: number;
    estimation_source: string;
  };
  pickup: {
    raw_text: string;
    resolved_name: string;
    coords: Coordinates;
    is_remote_off_road: boolean;
    max_vehicle_access: VehicleAccess;
  };
  destination: {
    raw_text: string;
    resolved_name: string;
    coords: Coordinates;
  };
  deadline_iso: string;
  first_mile_required: boolean;
  selected_first_mile?: SelectedFirstMile;
}

export interface AgentResponse {
  session_id: string;
  status: "needs_clarification" | "validated" | "fallback_to_form";
  clarification_turn: number;
  tool_calls_used: number;
  transcript?: string;
  question?: string;
  estimated_fields: Record<string, unknown>;
  first_mile_options: FirstMileOption[];
  excluded_modes: ExcludedMode[];
  allow_custom_landmark: boolean;
  shipment_id?: string;
  shipment?: ValidatedShipment;
  message?: string;
}

export interface OfflineDraft {
  id: string;
  created_at: string;
  payload: IntakeRequestPayload;
  audio_uri?: string;
}
