"""Integration tests for FastAPI endpoints, idempotency, voice intake, and guardrails."""

import io
import json
from fastapi.testclient import TestClient

from app.main import app


def test_intake_clarify_and_get_shipment_flow():
    with TestClient(app) as client:
        # 1. Intake with Tenglish text for BUS_042 (off-road -> needs first-mile selection)
        intake_resp = client.post(
            "/api/v1/agent/intake",
            json={
                "session_id": "sess_flow_1",
                "client_request_id": "req_1",
                "business_id": "BUS_042",
                "preferred_language": "te-en",
                "input_mode": "chat",
                "device_gps": {
                    "lat": 16.3422,
                    "lng": 80.4914,
                    "accuracy_meters": 12.0,
                    "is_at_pickup_location": True,
                },
                "raw_text": "Rendu wooden tables Vijayawada ki repu pampali",
            },
        )
        assert intake_resp.status_code == 200
        data = intake_resp.json()
        assert data["status"] == "needs_clarification"
        assert data["clarification_turn"] == 1
        assert data["tool_calls_used"] <= 5
        assert len(data["first_mile_options"]) >= 3
        # 2 wooden tables = 44kg > 35kg AND repu (< 48h) -> India Post excluded
        assert any(e["mode"] == "india_post" for e in data["excluded_modes"])

        # 2. Idempotency check: same session_id + client_request_id returns identical cached response
        dup_resp = client.post(
            "/api/v1/agent/intake",
            json={
                "session_id": "sess_flow_1",
                "client_request_id": "req_1",
                "business_id": "BUS_042",
                "preferred_language": "te-en",
                "input_mode": "chat",
                "raw_text": "Rendu wooden tables Vijayawada ki repu pampali",
            },
        )
        assert dup_resp.status_code == 200
        assert dup_resp.json()["clarification_turn"] == 1

        # 3. Clarify with selected_first_mile (LM_102)
        clarify_resp = client.post(
            "/api/v1/agent/clarify",
            json={
                "session_id": "sess_flow_1",
                "client_request_id": "req_2",
                "confirmed_fields": {"weight_kg": 45.0},
                "selected_first_mile": {
                    "source": "suggested",
                    "option_id": "LM_102",
                    "name": "Pedakakani NH-16 Bus Stop",
                    "mandal": "Pedakakani",
                    "district": "Guntur",
                    "coords": {"lat": 16.3480, "lng": 80.4990},
                    "max_vehicle_access": "large_truck",
                    "handoff_type": "highway_layby_handoff",
                    "lead_time_minutes": 15,
                    "driver_instructions": "Call 15 mins before reaching NH-16 stop",
                },
            },
        )
        assert clarify_resp.status_code == 200
        c_data = clarify_resp.json()
        assert c_data["status"] == "validated"
        shipment_id = c_data["shipment_id"]
        assert shipment_id.startswith("SHP_")
        assert c_data["shipment"]["cargo"]["weight_kg"] == 45.0

        # 4. Fetch persisted shipment
        get_resp = client.get(f"/api/v1/shipments/{shipment_id}")
        assert get_resp.status_code == 200
        assert get_resp.json()["shipment_id"] == shipment_id


def test_voice_multipart_intake():
    with TestClient(app) as client:
        fake_audio = io.BytesIO(b"RIFF....WAVEfmt ")
        resp = client.post(
            "/api/v1/agent/intake",
            data={
                "session_id": "sess_voice_1",
                "client_request_id": "req_v1",
                "business_id": "BUS_042",
                "preferred_language": "te-en",
                "input_mode": "voice",
                "device_gps": json.dumps({"lat": 16.3422, "lng": 80.4914, "accuracy_meters": 20.0, "is_at_pickup_location": True}),
            },
            files={"audio_file": ("voice_note.m4a", fake_audio, "audio/m4a")},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["transcript"] is not None
        assert data["status"] == "needs_clarification"


def test_max_2_clarification_turns_fallback_to_form():
    with TestClient(app) as client:
        # Turn 0 -> Clarification 1 (missing destination, deadline, cargo)
        r1 = client.post(
            "/api/v1/agent/intake",
            json={
                "session_id": "sess_guard_1",
                "client_request_id": "g_1",
                "business_id": "BUS_042",
                "input_mode": "chat",
                "raw_text": "Need to send items",
            },
        )
        assert r1.json()["status"] == "needs_clarification"
        assert r1.json()["clarification_turn"] == 1

        # Clarification 2 (still incomplete)
        r2 = client.post(
            "/api/v1/agent/clarify",
            json={
                "session_id": "sess_guard_1",
                "client_request_id": "g_2",
                "reply_text": "2 tables",
            },
        )
        assert r2.json()["status"] == "needs_clarification"
        assert r2.json()["clarification_turn"] == 2

        # Clarification 3 (exceeds max 2 -> fallback_to_form)
        r3 = client.post(
            "/api/v1/agent/clarify",
            json={
                "session_id": "sess_guard_1",
                "client_request_id": "g_3",
                "reply_text": "maybe later",
            },
        )
        assert r3.json()["status"] == "fallback_to_form"
        assert r3.json()["estimated_fields"]["product_type"] == "wooden_table"
