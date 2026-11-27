import axios from "axios";
import { Platform } from "react-native";
import {
  AgentResponse,
  ClarifyRequestPayload,
  IntakeRequestPayload,
} from "../types/shipment";

// Default local dev URL (Android emulator uses 10.0.2.2; iOS/web use localhost)
const DEFAULT_BASE_URL =
  Platform.OS === "android" ? "http://10.0.2.2:8000" : "http://localhost:8000";

export const apiClient = axios.create({
  baseURL: process.env.EXPO_PUBLIC_API_URL || DEFAULT_BASE_URL,
  timeout: 20000,
});

export async function submitIntakeJson(
  payload: IntakeRequestPayload
): Promise<AgentResponse> {
  const { data } = await apiClient.post<AgentResponse>(
    "/api/v1/agent/intake",
    payload
  );
  return data;
}

export async function submitIntakeVoice(
  payload: IntakeRequestPayload,
  audioUri: string
): Promise<AgentResponse> {
  const form = new FormData();
  form.append("session_id", payload.session_id);
  form.append("client_request_id", payload.client_request_id);
  form.append("business_id", payload.business_id);
  form.append("preferred_language", payload.preferred_language);
  form.append("input_mode", "voice");
  form.append("timestamp_utc", payload.timestamp_utc);

  if (payload.device_gps) {
    form.append("device_gps", JSON.stringify(payload.device_gps));
  }
  if (payload.raw_text) {
    form.append("raw_text", payload.raw_text);
  }

  form.append("audio_file", {
    uri: audioUri,
    name: "voice_note.m4a",
    type: "audio/m4a",
  } as unknown as Blob);

  const { data } = await apiClient.post<AgentResponse>(
    "/api/v1/agent/intake",
    form,
    {
      headers: { "Content-Type": "multipart/form-data" },
    }
  );
  return data;
}

export async function submitClarification(
  payload: ClarifyRequestPayload
): Promise<AgentResponse> {
  const { data } = await apiClient.post<AgentResponse>(
    "/api/v1/agent/clarify",
    payload
  );
  return data;
}

export async function fetchShipment(shipmentId: string) {
  const { data } = await apiClient.get(`/api/v1/shipments/${shipmentId}`);
  return data;
}
