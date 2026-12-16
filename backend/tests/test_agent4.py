"""Unit and API tests for Agent 4: Route Optimisation Agent."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent4 import models as _agent4_models  # noqa: F401
from app.agent4.graph import (
    run_exception_pipeline,
    run_optimization_pipeline,
    run_reoptimization_pipeline,
)
from app.agent4.routing_engine import RouteMatrixCache
from app.agent4.schemas import (
    DynamicReoptimizeRequest,
    ExceptionRequest,
    GpsTelemetrySnapshot,
    LocationInput,
    RouteOptimizationRequest,
    ShipmentStopSpec,
    VehicleProfile,
)
from app.database import Base, get_db
from app.main import app


def _make_test_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    SessionTesting = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return SessionTesting()


def _vijayawada_depot() -> LocationInput:
    return LocationInput(
        location_id="DEP_VJA",
        location_name="Vijayawada Autonagar",
        village_or_panchayat="Vijayawada",
        district="NTR",
        state="Andhra Pradesh",
        road_class="nh",
    )


def _guntur_loc() -> LocationInput:
    return LocationInput(
        location_id="LOC_GNT",
        location_name="Guntur Mirchi Yard",
        village_or_panchayat="Guntur",
        district="Guntur",
        state="Andhra Pradesh",
        road_class="nh",
    )


def _tenali_loc() -> LocationInput:
    return LocationInput(
        location_id="LOC_TNL",
        location_name="Tenali Mandi",
        village_or_panchayat="Tenali",
        district="Guntur",
        state="Andhra Pradesh",
        road_class="sh",
    )


def _mangalagiri_loc() -> LocationInput:
    return LocationInput(
        location_id="LOC_MGL",
        location_name="Mangalagiri",
        village_or_panchayat="Mangalagiri",
        district="Guntur",
        state="Andhra Pradesh",
        road_class="sh",
    )


def _base_vehicle(vehicle_type: str = "tata_ace", max_weight_kg: float = 1000.0, width_m: float = 1.65) -> VehicleProfile:
    return VehicleProfile(
        vehicle_id="VEH_01",
        transporter_id="TR_RAJU_01",
        transporter_name="Raju Rural Logistics",
        vehicle_type=vehicle_type,
        max_weight_kg=max_weight_kg,
        max_volume_cft=120.0,
        width_meters=width_m,
        height_meters=2.0,
        fuel_type="diesel",
        interstate_permitted=False,
        toll_inclusion_status="excluded",
        depot_location=_vijayawada_depot(),
    )


@pytest.mark.asyncio
async def test_a_vijayawada_guntur_tenali_3stop_vrptw():
    """(a) Vijayawada-Guntur-Tenali 3-stop CVRP/VRPTW sequencing with time & capacity breakdown."""
    db = _make_test_db()
    req = RouteOptimizationRequest(
        reference_id="CONS_VJA_GNT_TNL",
        departure_time_iso="2026-11-28T07:00:00+05:30",
        vehicle=_base_vehicle(),
        shipments=[
            ShipmentStopSpec(
                shipment_id="SHP_1",
                pickup_location=_vijayawada_depot(),
                delivery_location=_guntur_loc(),
                weight_kg=400.0,
                volume_cft=40.0,
                earliest_pickup_iso="2026-11-28T07:00:00+05:30",
                latest_delivery_iso="2026-11-28T13:00:00+05:30",
            ),
            ShipmentStopSpec(
                shipment_id="SHP_2",
                pickup_location=_mangalagiri_loc(),
                delivery_location=_tenali_loc(),
                weight_kg=350.0,
                volume_cft=35.0,
                earliest_pickup_iso="2026-11-28T07:30:00+05:30",
                latest_delivery_iso="2026-11-28T15:00:00+05:30",
            ),
        ],
    )

    resp = await run_optimization_pipeline(req, db=db)
    assert resp.status == "proposed"
    assert resp.recommended_route is not None
    assert len(resp.alternatives) >= 3
    rec = resp.recommended_route
    assert rec.total_distance_km > 0
    assert rec.estimated_driving_minutes > 0
    assert rec.estimated_operational_minutes > 0
    assert rec.fuel_estimate.measurement_status == "estimated"
    assert rec.toll_estimate.toll_inclusion_status == "excluded"
    # Depot + 2 pickups + 2 deliveries = 5 stops
    assert len(rec.stops) == 5
    assert resp.agent5_handoff.target_agent == "agent5"
    assert resp.agent6_handoff.target_agent == "agent6"


@pytest.mark.asyncio
async def test_b_duplicate_village_disambiguation():
    """(b) Duplicate village name ('Gollapudi' without district) halts and requests disambiguation."""
    req = RouteOptimizationRequest(
        reference_id="SHP_DISAMBIG",
        departure_time_iso="2026-11-28T08:00:00+05:30",
        vehicle=_base_vehicle(),
        shipments=[
            ShipmentStopSpec(
                shipment_id="SHP_DUP",
                pickup_location=LocationInput(
                    location_id="LOC_DUP",
                    village_or_panchayat="Gollapudi",
                    district="",  # Intentionally omitted
                    state="Andhra Pradesh",
                ),
                delivery_location=_guntur_loc(),
                weight_kg=200.0,
                volume_cft=20.0,
                earliest_pickup_iso="2026-11-28T08:00:00+05:30",
                latest_delivery_iso="2026-11-28T16:00:00+05:30",
            )
        ],
    )

    resp = await run_optimization_pipeline(req)
    assert resp.status == "disambiguation_required"
    assert resp.recommended_route is None
    assert len(resp.disambiguation_requests) == 1
    assert resp.disambiguation_requests[0].reason == "ambiguous_multiple_matches"
    assert len(resp.disambiguation_requests[0].candidates) == 2


@pytest.mark.asyncio
async def test_c_narrow_village_road_heavy_vehicle_restriction_fallback():
    """(c) Heavy vehicle (Eicher 14ft) on narrow unpaved Pedakakani road -> infeasible + feeder/hub fallback."""
    pedakakani = LocationInput(
        location_id="LOC_PDK",
        location_name="Pedakakani Village",
        village_or_panchayat="Pedakakani",
        district="Guntur",
        state="Andhra Pradesh",
        road_class="village_unpaved",
    )
    req = RouteOptimizationRequest(
        reference_id="SHP_NARROW",
        departure_time_iso="2026-11-28T08:00:00+05:30",
        vehicle=_base_vehicle(vehicle_type="eicher_14ft", max_weight_kg=5000.0, width_m=2.35),
        shipments=[
            ShipmentStopSpec(
                shipment_id="SHP_PDK_1",
                pickup_location=pedakakani,
                delivery_location=_vijayawada_depot(),
                weight_kg=800.0,
                volume_cft=60.0,
                earliest_pickup_iso="2026-11-28T08:00:00+05:30",
                latest_delivery_iso="2026-11-28T18:00:00+05:30",
            )
        ],
    )

    resp = await run_optimization_pipeline(req)
    assert resp.status == "infeasible"
    assert resp.infeasibility is not None
    assert resp.infeasibility.is_infeasible is True
    opt_types = {a.option_type for a in resp.infeasibility.alternatives}
    assert "smaller_feeder_vehicle" in opt_types
    assert "transfer_hub_split" in opt_types


@pytest.mark.asyncio
async def test_d_deadline_infeasibility_with_structured_alternatives():
    """(d) Impossible delivery deadline returns exact infeasibility reason and structured alternatives."""
    req = RouteOptimizationRequest(
        reference_id="SHP_IMPOSSIBLE_DL",
        departure_time_iso="2026-11-28T10:00:00+05:30",
        vehicle=_base_vehicle(),
        shipments=[
            ShipmentStopSpec(
                shipment_id="SHP_TIGHT",
                pickup_location=_vijayawada_depot(),
                delivery_location=_tenali_loc(),
                weight_kg=300.0,
                volume_cft=30.0,
                earliest_pickup_iso="2026-11-28T10:00:00+05:30",
                # Only 10 minutes to load + drive ~40km -> impossible
                latest_delivery_iso="2026-11-28T10:10:00+05:30",
            )
        ],
    )

    resp = await run_optimization_pipeline(req)
    assert resp.status == "infeasible"
    assert resp.infeasibility is not None
    assert any(a.option_type == "revised_deadline" for a in resp.infeasibility.alternatives)


@pytest.mark.asyncio
async def test_e_gps_signal_loss_stale_state_retention():
    """(e) GPS signal loss retains last_known_location + timestamp and marks location_status='stale'."""
    db = _make_test_db()
    orig_req = RouteOptimizationRequest(
        reference_id="SHP_GPS_TEST",
        departure_time_iso="2026-11-28T08:00:00+05:30",
        vehicle=_base_vehicle(),
        shipments=[
            ShipmentStopSpec(
                shipment_id="SHP_G1",
                pickup_location=_vijayawada_depot(),
                delivery_location=_guntur_loc(),
                weight_kg=300.0,
                volume_cft=30.0,
                earliest_pickup_iso="2026-11-28T08:00:00+05:30",
                latest_delivery_iso="2026-11-28T16:00:00+05:30",
            )
        ],
    )
    initial = await run_optimization_pipeline(orig_req, db=db)

    exc_req = ExceptionRequest(
        route_id=initial.route_id,
        exception_type="gps_signal_loss",
        reason="No cellular tower ping near Mangalagiri",
        current_time_iso="2026-11-28T09:15:00+05:30",
        gps_snapshot=GpsTelemetrySnapshot(
            lat=16.4307,
            lng=80.5525,
            timestamp_iso="2026-11-28T09:02:00+05:30",
            signal_lost=True,
        ),
        original_request=orig_req,
    )

    resp = await run_exception_pipeline(exc_req, db=db)
    assert resp.status == "active"
    assert resp.location_status == "stale"
    assert resp.last_known_location is not None
    assert resp.last_known_location["lat"] == 16.4307
    assert resp.last_known_location["timestamp_iso"] == "2026-11-28T09:02:00+05:30"


@pytest.mark.asyncio
async def test_f_mid_transit_shipment_cancellation_reoptimization():
    """(f) Mid-transit shipment cancellation dynamically re-optimizes remaining stops and logs revision."""
    db = _make_test_db()
    orig_req = RouteOptimizationRequest(
        reference_id="CONS_CANCEL",
        departure_time_iso="2026-11-28T07:00:00+05:30",
        vehicle=_base_vehicle(),
        shipments=[
            ShipmentStopSpec(
                shipment_id="SHP_KEEP",
                pickup_location=_vijayawada_depot(),
                delivery_location=_guntur_loc(),
                weight_kg=300.0,
                volume_cft=30.0,
                earliest_pickup_iso="2026-11-28T07:00:00+05:30",
                latest_delivery_iso="2026-11-28T15:00:00+05:30",
            ),
            ShipmentStopSpec(
                shipment_id="SHP_DROP",
                pickup_location=_mangalagiri_loc(),
                delivery_location=_tenali_loc(),
                weight_kg=250.0,
                volume_cft=25.0,
                earliest_pickup_iso="2026-11-28T07:30:00+05:30",
                latest_delivery_iso="2026-11-28T16:00:00+05:30",
            ),
        ],
    )
    initial = await run_optimization_pipeline(orig_req, db=db)
    assert len(initial.recommended_route.stops) == 5

    reopt_req = DynamicReoptimizeRequest(
        route_id=initial.route_id,
        trigger_type="shipment_cancellation",
        reason="Sender cancelled SHP_DROP mid-transit",
        current_time_iso="2026-11-28T08:00:00+05:30",
        cancelled_shipment_ids=["SHP_DROP"],
        original_request=orig_req,
    )
    revised = await run_reoptimization_pipeline(reopt_req, db=db)
    assert revised.status == "reoptimized"
    assert revised.recommended_route is not None
    # Only depot + SHP_KEEP pickup + SHP_KEEP delivery = 3 stops
    assert len(revised.recommended_route.stops) == 3
    assert all(st.shipment_id != "SHP_DROP" for st in revised.recommended_route.stops)


@pytest.mark.asyncio
async def test_g_unknown_toll_and_offline_stale_redis_cache():
    """(g) Unknown road class yields unknown toll (never fabricated) and stale cache sets data_freshness='stale'."""
    unknown_a = LocationInput(
        location_id="LOC_UNK_A",
        location_name="Remote Hamlet A",
        lat=16.5100,
        lng=80.6500,
        road_class="unknown",
    )
    unknown_b = LocationInput(
        location_id="LOC_UNK_B",
        location_name="Remote Hamlet B",
        lat=16.3200,
        lng=80.4500,
        road_class="unknown",
    )
    vehicle = _base_vehicle()
    vehicle.toll_inclusion_status = "unknown"
    vehicle.depot_location = unknown_a

    req = RouteOptimizationRequest(
        reference_id="SHP_STALE_TOLL",
        departure_time_iso="2026-11-28T08:00:00+05:30",
        vehicle=vehicle,
        shipments=[
            ShipmentStopSpec(
                shipment_id="SHP_U1",
                pickup_location=unknown_a,
                delivery_location=unknown_b,
                weight_kg=200.0,
                volume_cft=20.0,
                earliest_pickup_iso="2026-11-28T08:00:00+05:30",
                latest_delivery_iso="2026-11-28T16:00:00+05:30",
            )
        ],
    )

    # Pre-seed stale matrix cache for these coordinates
    cache = RouteMatrixCache()
    coords = [(16.51, 80.65), (16.32, 80.45)]
    key = RouteMatrixCache.build_key(coords, "osrm", "best_road_accessibility")
    cache.set(
        key,
        {"distance_matrix_km": [[0.0, 31.5], [31.5, 0.0]], "duration_matrix_min": [[0.0, 58.0], [58.0, 0.0]]},
        force_stale_for_test=True,
    )

    resp = await run_optimization_pipeline(req, matrix_cache=cache)
    assert resp.data_freshness == "stale"
    assert resp.recommended_route is not None
    assert resp.recommended_route.requires_local_confirmation is True
    assert resp.recommended_route.toll_estimate.measurement_status == "unknown"
    assert resp.recommended_route.toll_estimate.estimated_toll_inr is None
    assert resp.recommended_route.toll_estimate.toll_inclusion_status == "unknown"


def test_fastapi_agent4_endpoints_and_history():
    """Verify FastAPI /agent4/optimize, /reoptimize, /exception, and /routes/{id}/history."""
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
    try:
        client = TestClient(app)
        opt_payload = RouteOptimizationRequest(
            reference_id="API_TEST_01",
            departure_time_iso="2026-11-28T07:00:00+05:30",
            vehicle=_base_vehicle(),
            shipments=[
                ShipmentStopSpec(
                    shipment_id="SHP_API_1",
                    pickup_location=_vijayawada_depot(),
                    delivery_location=_guntur_loc(),
                    weight_kg=300.0,
                    volume_cft=30.0,
                    earliest_pickup_iso="2026-11-28T07:00:00+05:30",
                    latest_delivery_iso="2026-11-28T15:00:00+05:30",
                )
            ],
        ).model_dump()

        r1 = client.post("/agent4/optimize", json=opt_payload)
        assert r1.status_code == 200
        route_id = r1.json()["route_id"]

        exc_payload = ExceptionRequest(
            route_id=route_id,
            exception_type="vehicle_breakdown",
            reason="Clutch failure near Mangalagiri",
            current_time_iso="2026-11-28T08:30:00+05:30",
            gps_snapshot=GpsTelemetrySnapshot(lat=16.4307, lng=80.5525, timestamp_iso="2026-11-28T08:29:00+05:30"),
            original_request=RouteOptimizationRequest(**opt_payload),
        ).model_dump()
        r2 = client.post("/agent4/exception", json=exc_payload)
        assert r2.status_code == 200
        assert r2.json()["status"] == "diverted_breakdown"
        assert r2.json()["replacement_vehicle_request"]["target_agent"] == "agent3"

        r3 = client.get(f"/agent4/routes/{route_id}/history")
        assert r3.status_code == 200
        hist = r3.json()
        assert hist["route_id"] == route_id
        assert len(hist["revisions"]) == 2
        assert len(hist["history_events"]) == 2
    finally:
        app.dependency_overrides.clear()
