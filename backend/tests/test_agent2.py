"""Unit & API tests for Agent 2: Shipment Consolidation Agent."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent2.config import Agent2Settings
from app.agent2.graph import run_consolidation_pipeline
from app.agent2.models import ConsolidationGroup
from app.database import Base, get_db
from app.main import app
from app.models import EventOutbox, ShipmentRecord


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture()
def client(db_session):
    def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _make_shipment(
    shipment_id: str,
    business_id: str,
    product_type: str,
    weight_kg: float,
    volume_cft: float,
    pickup_lat: float,
    pickup_lng: float,
    pickup_name: str,
    dest_lat: float,
    dest_lng: float,
    dest_name: str,
    earliest_iso: str,
    deadline_iso: str,
    priority: str = "normal",
    handling_requirements: list[str] | None = None,
) -> ShipmentRecord:
    return ShipmentRecord(
        shipment_id=shipment_id,
        session_id=f"sess_{shipment_id}",
        business_id=business_id,
        status="validated",
        payload={
            "shipment_id": shipment_id,
            "business_id": business_id,
            "cargo": {
                "product_type": product_type,
                "quantity": 10,
                "unit": "units",
                "weight_kg": weight_kg,
                "volume_cft": volume_cft,
                "estimation_source": "lookup_table",
            },
            "pickup": {
                "raw_text": pickup_name,
                "resolved_name": pickup_name,
                "coords": {"lat": pickup_lat, "lng": pickup_lng},
            },
            "destination": {
                "raw_text": dest_name,
                "resolved_name": dest_name,
                "coords": {"lat": dest_lat, "lng": dest_lng},
            },
            "earliest_pickup_iso": earliest_iso,
            "deadline_iso": deadline_iso,
            "priority": priority,
            "handling_requirements": handling_requirements or [],
        },
    )


def _seed_sample_dataset(db_session, now: datetime):
    earliest = now.isoformat()
    normal_deadline = (now + timedelta(hours=24)).isoformat()
    urgent_deadline = (now + timedelta(hours=5)).isoformat()

    # 3 compatible shipments from Pedakakani/Guntur corridor -> Vijayawada (100 + 150 + 200 = 450 kg)
    s1 = _make_shipment(
        "SHP_VJA_100",
        "BUS_001",
        "rice_bag",
        100.0,
        10.0,
        16.3422,
        80.4914,
        "Pedakakani",
        16.5062,
        80.6480,
        "Vijayawada",
        earliest,
        normal_deadline,
        handling_requirements=["food_grade"],
    )
    s2 = _make_shipment(
        "SHP_VJA_150",
        "BUS_002",
        "pickle_box",
        150.0,
        15.0,
        16.3380,
        80.4880,
        "Pedakakani South",
        16.5100,
        80.6500,
        "Vijayawada",
        earliest,
        normal_deadline,
        handling_requirements=["food_grade", "keep_upright"],
    )
    s3 = _make_shipment(
        "SHP_VJA_200",
        "BUS_003",
        "wooden_table",
        200.0,
        25.0,
        16.3450,
        80.4950,
        "Pedakakani Main",
        16.5020,
        80.6450,
        "Vijayawada",
        earliest,
        normal_deadline,
        handling_requirements=["fragile"],
    )
    # 1 incompatible fertilizer shipment on the same corridor
    s4 = _make_shipment(
        "SHP_FERT_180",
        "BUS_004",
        "chemical_fertilizer",
        180.0,
        14.0,
        16.3400,
        80.4900,
        "Pedakakani Agro",
        16.5060,
        80.6485,
        "Vijayawada",
        earliest,
        normal_deadline,
        handling_requirements=["hazmat_chemical"],
    )
    # 1 urgent shipment (different corridor: Tenali -> Hyderabad)
    s5 = _make_shipment(
        "SHP_URG_090",
        "BUS_005",
        "handloom_bundle",
        90.0,
        12.0,
        16.2428,
        80.6400,
        "Tenali",
        17.3850,
        78.4867,
        "Hyderabad",
        earliest,
        urgent_deadline,
        priority="urgent",
    )

    db_session.add_all([s1, s2, s3, s4, s5])
    db_session.commit()


def test_consolidation_sample_dataset_safety_capacity_and_urgency(db_session):
    now = datetime(2026, 11, 27, 10, 0, 0, tzinfo=timezone.utc)
    _seed_sample_dataset(db_session, now)

    settings = Agent2Settings(enable_llm=False, enable_osrm_http=False)
    result = run_consolidation_pipeline(
        db=db_session,
        trigger="scheduled_batch",
        reference_time_iso=now.isoformat(),
        settings=settings,
    )

    assert len(result.consolidated_groups) == 1
    grp = result.consolidated_groups[0]
    assert set(grp.shipment_ids) == {"SHP_VJA_100", "SHP_VJA_150", "SHP_VJA_200"}
    assert grp.total_weight_kg == 450.0
    assert grp.vehicle_tier == "mini_truck_500"
    assert grp.weight_utilization_pct == 90.0
    assert grp.estimated_savings > 0
    assert grp.dispatch_recommendation == "dispatch_now"
    assert "SHP_VJA_100" in grp.explanation
    assert "450" in grp.explanation

    # Fertilizer and urgent shipments must NOT be in the food+furniture group
    assert "SHP_FERT_180" not in grp.shipment_ids
    assert "SHP_URG_090" not in grp.shipment_ids

    ungrouped_map = {u.shipment_id: u for u in result.ungrouped_shipments}
    assert "SHP_FERT_180" in ungrouped_map
    assert ungrouped_map["SHP_FERT_180"].reason_code == "safety_incompatible"

    assert "SHP_URG_090" in ungrouped_map
    assert ungrouped_map["SHP_URG_090"].dispatch_recommendation == "dispatch_now"
    assert ungrouped_map["SHP_URG_090"].wait_until_iso is None

    # Outbox event emitted for Agent 6
    outbox = db_session.query(EventOutbox).filter(EventOutbox.event_type == "agent2.consolidation.proposed").all()
    assert len(outbox) == 1


def test_under_utilized_group_recommends_wait_when_slack_available(db_session):
    now = datetime(2026, 11, 27, 10, 0, 0, tzinfo=timezone.utc)
    earliest = now.isoformat()
    generous_deadline = (now + timedelta(hours=36)).isoformat()

    # Two small shipments totaling 120 kg (<60% of 500 kg mini_truck)
    db_session.add_all(
        [
            _make_shipment(
                "SHP_SMALL_1",
                "BUS_10",
                "handloom_bundle",
                60.0,
                8.0,
                16.3422,
                80.4914,
                "Pedakakani",
                16.5062,
                80.6480,
                "Vijayawada",
                earliest,
                generous_deadline,
            ),
            _make_shipment(
                "SHP_SMALL_2",
                "BUS_11",
                "cotton_bale",
                60.0,
                8.0,
                16.3400,
                80.4900,
                "Pedakakani",
                16.5070,
                80.6490,
                "Vijayawada",
                earliest,
                generous_deadline,
            ),
        ]
    )
    db_session.commit()

    settings = Agent2Settings(enable_llm=False, enable_osrm_http=False)
    result = run_consolidation_pipeline(
        db=db_session,
        reference_time_iso=now.isoformat(),
        settings=settings,
    )

    assert len(result.consolidated_groups) == 1
    grp = result.consolidated_groups[0]
    assert grp.weight_utilization_pct < 60.0
    assert grp.dispatch_recommendation == "wait_for_more_shipments"
    assert grp.wait_until_iso is not None


def test_locked_approved_group_not_modified_without_override(db_session):
    now = datetime(2026, 11, 27, 10, 0, 0, tzinfo=timezone.utc)
    _seed_sample_dataset(db_session, now)
    settings = Agent2Settings(enable_llm=False, enable_osrm_http=False)

    first = run_consolidation_pipeline(db=db_session, reference_time_iso=now.isoformat(), settings=settings)
    gid = first.consolidated_groups[0].consolidation_id

    # Simulate Agent 6 approving the group
    db_grp = db_session.get(ConsolidationGroup, gid)
    assert db_grp is not None
    db_grp.status = "approved"
    db_session.commit()

    # Re-run without override: approved group must remain untouched
    second = run_consolidation_pipeline(db=db_session, reference_time_iso=now.isoformat(), settings=settings)
    assert gid in second.preserved_locked_group_ids
    db_session.refresh(db_grp)
    assert db_grp.status == "approved"


def test_fastapi_endpoints_consolidate_recheck_and_get_group(client, db_session, monkeypatch):
    from app.agent2.config import get_agent2_settings

    now = datetime(2026, 11, 27, 10, 0, 0, tzinfo=timezone.utc)
    _seed_sample_dataset(db_session, now)

    # Ensure deterministic offline test execution
    monkeypatch.setenv("ENABLE_LLM", "false")
    get_agent2_settings.cache_clear()

    resp = client.post(
        "/agent2/consolidate",
        json={"trigger": "new_shipment", "reference_time_iso": now.isoformat()},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["consolidated_groups"]) == 1
    gid = data["consolidated_groups"][0]["consolidation_id"]

    # GET group status
    get_resp = client.get(f"/agent2/groups/{gid}")
    assert get_resp.status_code == 200
    grp_detail = get_resp.json()
    assert grp_detail["consolidation_id"] == gid
    assert grp_detail["status"] == "proposed"
    assert grp_detail["total_weight_kg"] == 450.0

    # Cancel one shipment and trigger recheck
    recheck_resp = client.post(
        "/agent2/recheck",
        json={"cancelled_shipment_ids": ["SHP_VJA_200"], "reference_time_iso": now.isoformat()},
    )
    assert recheck_resp.status_code == 200
    recheck_data = recheck_resp.json()
    assert len(recheck_data["consolidated_groups"]) == 1
    new_grp = recheck_data["consolidated_groups"][0]
    assert set(new_grp["shipment_ids"]) == {"SHP_VJA_100", "SHP_VJA_150"}
    assert new_grp["total_weight_kg"] == 250.0

    # Unknown group returns 404
    missing_resp = client.get("/agent2/groups/GRP_DOES_NOT_EXIST")
    assert missing_resp.status_code == 404

    # Swagger placeholder "string" for reference_time_iso should not 500
    swagger_resp = client.post(
        "/agent2/consolidate",
        json={"trigger": "scheduled_batch", "reference_time_iso": "string"},
    )
    assert swagger_resp.status_code == 200

    # Invalid non-placeholder ISO string returns 422 instead of 500
    bad_resp = client.post(
        "/agent2/consolidate",
        json={"trigger": "scheduled_batch", "reference_time_iso": "not-a-date"},
    )
    assert bad_resp.status_code == 422
