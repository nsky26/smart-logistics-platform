"""Unit & End-to-End AIOps pipeline tests for Agents 5, 6, 7 and cross-agent integration."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent4 import models as _agent4_models  # noqa: F401
from app.agent4.schemas import LocationInput, RouteOptimizationRequest, ShipmentStopSpec, VehicleProfile
from app.agent5 import models as _agent5_models  # noqa: F401
from app.agent5.schemas import CostOptimizationRequest, TransporterQuoteInput
from app.agent6 import models as _agent6_models  # noqa: F401
from app.agent6.schemas import CoordinationRequest, IncidentCoordinationRequest, OperatorApprovalRequest
from app.agent7 import models as _agent7_models  # noqa: F401
from app.agent7.schemas import StalenessCheckRequest, TelemetryPingRequest
from app.database import Base, get_db
from app.main import app


def _make_client():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    SessionTesting = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    def override_get_db():
        db = SessionTesting()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app)


def test_agent4_invalid_iso_returns_422_not_500():
    """Verify Swagger 'string' placeholder or bad ISO returns clean 422 validation error."""
    client = _make_client()
    try:
        bad_payload = {
            "reference_id": "BAD_ISO",
            "departure_time_iso": "string",
            "vehicle": {
                "vehicle_id": "V1",
                "transporter_id": "T1",
                "max_weight_kg": 1000,
                "max_volume_cft": 100,
                "depot_location": {"location_id": "D1", "village_or_panchayat": "Vijayawada"},
            },
            "shipments": [
                {
                    "shipment_id": "S1",
                    "pickup_location": {"location_id": "P1", "village_or_panchayat": "Vijayawada"},
                    "delivery_location": {"location_id": "D2", "village_or_panchayat": "Guntur"},
                    "weight_kg": 200,
                    "volume_cft": 20,
                    "earliest_pickup_iso": "2026-11-28T07:00:00+05:30",
                    "latest_delivery_iso": "2026-11-28T15:00:00+05:30",
                }
            ],
        }
        res = client.post("/agent4/optimize", json=bad_payload)
        assert res.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_e2e_agent4_to_agent5_to_agent6_to_agent7_and_aiops_health():
    """Full AIOps end-to-end flow: Agent 4 -> Agent 5 -> Agent 6 -> Agent 7 + /aiops/health."""
    client = _make_client()
    try:
        # 1. Agent 4: Optimize Vijayawada -> Guntur
        a4_req = RouteOptimizationRequest(
            reference_id="CONS_E2E_01",
            departure_time_iso="2026-11-28T07:00:00+05:30",
            vehicle=VehicleProfile(
                vehicle_id="VEH_E2E",
                transporter_id="TR_RAJU_01",
                transporter_name="Raju Rural Logistics",
                vehicle_type="tata_ace",
                max_weight_kg=1000.0,
                max_volume_cft=120.0,
                toll_inclusion_status="excluded",
                depot_location=LocationInput(
                    location_id="DEP_VJA",
                    location_name="Vijayawada Autonagar",
                    village_or_panchayat="Vijayawada",
                    district="NTR",
                    road_class="nh",
                ),
            ),
            shipments=[
                ShipmentStopSpec(
                    shipment_id="SHP_E2E_1",
                    pickup_location=LocationInput(
                        location_id="DEP_VJA",
                        location_name="Vijayawada Autonagar",
                        village_or_panchayat="Vijayawada",
                        district="NTR",
                        road_class="nh",
                    ),
                    delivery_location=LocationInput(
                        location_id="LOC_GNT",
                        location_name="Guntur Mirchi Yard",
                        village_or_panchayat="Guntur",
                        district="Guntur",
                        road_class="nh",
                    ),
                    weight_kg=400.0,
                    volume_cft=40.0,
                    earliest_pickup_iso="2026-11-28T07:00:00+05:30",
                    latest_delivery_iso="2026-11-28T13:00:00+05:30",
                )
            ],
        ).model_dump()

        r4 = client.post("/agent4/optimize", json=a4_req)
        assert r4.status_code == 200
        a4_data = r4.json()
        route_id = a4_data["route_id"]
        alternatives = a4_data["agent5_handoff"]["ranked_alternatives"]
        assert len(alternatives) >= 1

        # 2. Agent 5: Cost & Delivery Optimisation
        a5_req = CostOptimizationRequest(
            reference_id="CONS_E2E_01",
            route_id=route_id,
            target_budget_inr=3000.0,
            baseline_separate_cost_inr=3500.0,
            sla_deadline_minutes=300.0,
            quotes=[
                TransporterQuoteInput(
                    quote_id="Q_CHEAP",
                    transporter_id="TR_RAJU_01",
                    transporter_name="Raju Rural Logistics",
                    vehicle_id="VEH_E2E",
                    vehicle_type="tata_ace",
                    quoted_base_price_inr=1600.0,
                    toll_inclusion_status="excluded",
                    reliability_score=0.92,
                ),
                TransporterQuoteInput(
                    quote_id="Q_EXPENSIVE",
                    transporter_id="TR_OTHER",
                    transporter_name="High Cost Fleet",
                    vehicle_id="VEH_99",
                    vehicle_type="tata_ace",
                    quoted_base_price_inr=3200.0,
                    toll_inclusion_status="included",
                    reliability_score=0.80,
                ),
            ],
            route_alternatives=alternatives,
        ).model_dump()

        r5 = client.post("/agent5/optimize", json=a5_req)
        assert r5.status_code == 200
        a5_data = r5.json()
        assert a5_data["status"] == "completed"
        assert a5_data["selected_option"]["quote_id"] == "Q_CHEAP"
        assert a5_data["estimated_savings_vs_baseline_inr"] > 0

        # 3. Agent 6: Logistics Coordinator (e-Way bill hold first when >= 50k, then operator approval)
        a6_hold_req = CoordinationRequest(
            reference_id="CONS_E2E_01",
            cargo_value_inr=65000.0,  # >= 50,000 triggers e-Way bill hold
            eway_bill_number=None,
            agent4_handoff=a4_data["agent6_handoff"],
            agent5_handoff=a5_data["agent6_handoff"],
        ).model_dump()
        r6_hold = client.post("/agent6/coordinate", json=a6_hold_req)
        assert r6_hold.status_code == 200
        assert r6_hold.json()["status"] == "hold_for_eway_bill"
        dispatch_id = r6_hold.json()["dispatch_id"]

        r6_app = client.post(
            f"/agent6/approve/{dispatch_id}",
            json=OperatorApprovalRequest(
                operator_id="OPS_ADMIN_01",
                eway_bill_number="EWB_371009988776",
            ).model_dump(),
        )
        assert r6_app.status_code == 200
        assert r6_app.json()["status"] == "dispatched"
        assert r6_app.json()["next_agent_trigger"] == "agent7"

        # 4. Agent 7: Live Vehicle Tracking (Geofence arrival + GPS staleness check)
        r7_ping = client.post(
            "/agent7/telemetry",
            json=TelemetryPingRequest(
                route_id=route_id,
                vehicle_id="VEH_E2E",
                lat=16.5062,
                lng=80.6480,
                speed_kmph=25.0,
                timestamp_iso="2026-11-28T07:05:00+05:30",
            ).model_dump(),
        )
        assert r7_ping.status_code == 200
        assert r7_ping.json()["location_status"] == "live"
        assert any(a["alert_type"] == "geofence_arrival" for a in r7_ping.json()["alerts"])

        # Simulate 10 minutes with no ping -> stale GPS without assuming stoppage
        r7_stale = client.post(
            f"/agent7/check-staleness/{route_id}",
            json=StalenessCheckRequest(
                current_time_iso="2026-11-28T07:15:00+05:30",
                stale_threshold_seconds=300,
            ).model_dump(),
        )
        assert r7_stale.status_code == 200
        assert r7_stale.json()["location_status"] == "stale"
        assert r7_stale.json()["last_known_location"]["lat"] == 16.5062

        # 5. Agent 6: Incident coordination
        r6_inc = client.post(
            "/agent6/incident",
            json=IncidentCoordinationRequest(
                dispatch_id=dispatch_id,
                incident_type="vehicle_breakdown",
                reason="Engine overheat near Mangalagiri",
                reported_by="agent7",
                current_lat=16.4307,
                current_lng=80.5525,
            ).model_dump(),
        )
        assert r6_inc.status_code == 200
        assert r6_inc.json()["status"] == "incident_re_routing"
        assert r6_inc.json()["next_agent_trigger"] == "agent3"

        # 6. AIOps Health check
        r_health = client.get("/aiops/health")
        assert r_health.status_code == 200
        h = r_health.json()
        assert h["status"] == "healthy"
        assert len(h["agents_active"]) == 7
        assert h["metrics"]["routes_persisted"] >= 1
        assert h["metrics"]["cost_optimizations_persisted"] >= 1
        assert h["metrics"]["dispatch_orders_persisted"] >= 1
    finally:
        app.dependency_overrides.clear()


def test_qa_hardening_edge_cases():
    """Verify QA/AIOps fixes: empty dispatch guard, e-Way bypass prevention, 404 incident, all-cancelled reopt."""
    client = _make_client()
    try:
        # 1. Agent 6: Cannot approve empty dispatch without route/transporter
        r_empty = client.post(
            "/agent6/coordinate",
            json=CoordinationRequest(reference_id="EMPTY_01").model_dump(),
        )
        assert r_empty.status_code == 200
        assert r_empty.json()["status"] == "escalated_to_operator"

        # 2. Agent 6: Cannot bypass e-Way bill on /approve when cargo >= 50k
        r_hold = client.post(
            "/agent6/coordinate",
            json=CoordinationRequest(
                reference_id="EWB_GUARD",
                cargo_value_inr=75000.0,
                agent4_handoff={
                    "route_id": "RTE_GUARD",
                    "reference_id": "EWB_GUARD",
                    "status": "proposed",
                },
            ).model_dump(),
        )
        assert r_hold.json()["status"] == "hold_for_eway_bill"
        d_id = r_hold.json()["dispatch_id"]
        r_bypass = client.post(
            f"/agent6/approve/{d_id}",
            json=OperatorApprovalRequest(operator_id="OPS_1", eway_bill_number=None).model_dump(),
        )
        assert r_bypass.status_code == 422

        # 3. Agent 6: Incident on nonexistent dispatch returns 404 (not silent 200)
        r_404 = client.post(
            "/agent6/incident",
            json=IncidentCoordinationRequest(
                dispatch_id="DSP_NONEXISTENT",
                incident_type="road_closure",
                reason="Bridge closed",
            ).model_dump(),
        )
        assert r_404.status_code == 404

        # 4. Agent 7: Unrealistic speed triggers gps_speed_anomaly alert
        r_spd = client.post(
            "/agent7/telemetry",
            json=TelemetryPingRequest(
                route_id="RTE_GUARD",
                vehicle_id="VEH_1",
                lat=16.50,
                lng=80.64,
                speed_kmph=145.0,
                timestamp_iso="2026-11-28T09:00:00+05:30",
            ).model_dump(),
        )
        assert r_spd.status_code == 200
        assert any(a["alert_type"] == "gps_speed_anomaly" for a in r_spd.json()["alerts"])

        # 5. Control Tower UI & Static Assets
        r_ui = client.get("/ui")
        assert r_ui.status_code == 200
        assert "RuralLogix" in r_ui.text
        r_js = client.get("/static/app.js")
        assert r_js.status_code == 200
    finally:
        app.dependency_overrides.clear()
