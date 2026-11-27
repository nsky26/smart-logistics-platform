"""Unit tests for all 7 Agent 1 tools and strict India Post exclusion rules."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.seed import seed_database
from app.tools import (
    check_road_accessibility,
    estimate_cargo_specs,
    find_first_mile_options,
    get_business_profile,
    resolve_location,
    submit_validated_shipment,
)


def _make_test_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    seed_database(db)
    return db


def test_get_business_profile_bus_042():
    db = _make_test_db()
    biz = get_business_profile(db, "BUS_042")
    assert biz["found"] is True
    assert biz["village_or_town"] == "Pedakakani"
    assert biz["district"] == "Guntur"
    assert biz["is_remote_off_road"] is True
    assert biz["preferred_landmark_id"] == "LM_102"


def test_estimate_cargo_specs_lookup_and_tenglish():
    res = estimate_cargo_specs("wooden_table", 2, "pieces")
    assert res["weight_kg"] == 44.0
    assert res["volume_cft"] == 24.0
    assert res["estimation_source"] == "lookup_table"

    res_te = estimate_cargo_specs("avakaya", 3, "boxes")
    assert res_te["product_type"] == "pickle_box"
    assert res_te["weight_kg"] == 36.0


def test_resolve_location_with_gps():
    res = resolve_location(
        "Pedakakani workshop",
        {"lat": 16.3422, "lng": 80.4914, "accuracy_meters": 15.0, "is_at_pickup_location": True},
    )
    assert res["resolved"] is True
    assert res["mandal"] == "Pedakakani"
    assert res["used_device_gps"] is True


def test_check_road_accessibility_off_road():
    access = check_road_accessibility({"lat": 16.3422, "lng": 80.4914})
    assert access["is_remote_off_road"] is True
    assert access["max_vehicle_access"] == "two_wheeler"


def test_find_first_mile_options_excludes_india_post_over_35kg():
    db = _make_test_db()
    far_deadline = (datetime.now(timezone.utc) + timedelta(hours=72)).isoformat()
    res = find_first_mile_options(db, {"lat": 16.3422, "lng": 80.4914}, weight_kg=40.0, deadline_iso=far_deadline)
    modes = {o["mode"] for o in res["options"]}
    assert "india_post" not in modes
    assert "landmark_handoff" in modes
    assert "rtc_bus_cargo" in modes
    assert "micro_hub" in modes
    assert any(e["mode"] == "india_post" and "35 kg" in e["reason"] for e in res["excluded_modes"])


def test_find_first_mile_options_excludes_india_post_under_48h():
    db = _make_test_db()
    urgent_deadline = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()
    res = find_first_mile_options(db, {"lat": 16.3422, "lng": 80.4914}, weight_kg=10.0, deadline_iso=urgent_deadline)
    modes = {o["mode"] for o in res["options"]}
    assert "india_post" not in modes
    assert any(e["mode"] == "india_post" and "48 hours" in e["reason"] for e in res["excluded_modes"])


def test_find_first_mile_options_includes_india_post_when_eligible():
    db = _make_test_db()
    far_deadline = (datetime.now(timezone.utc) + timedelta(hours=72)).isoformat()
    res = find_first_mile_options(db, {"lat": 16.3422, "lng": 80.4914}, weight_kg=10.0, deadline_iso=far_deadline)
    modes = {o["mode"] for o in res["options"]}
    assert "india_post" in modes
    assert res["excluded_modes"] == []


def test_submit_validated_shipment():
    db = _make_test_db()
    deadline = (datetime.now(timezone.utc) + timedelta(hours=30)).isoformat()
    res = submit_validated_shipment(
        db,
        {
            "session_id": "sess_test_1",
            "business_id": "BUS_042",
            "preferred_language": "en",
            "cargo": {
                "product_type": "wooden_table",
                "quantity": 2,
                "unit": "pieces",
                "weight_kg": 44.0,
                "volume_cft": 24.0,
                "estimation_source": "lookup_table",
            },
            "pickup": {
                "raw_text": "Pedakakani workshop",
                "resolved_name": "Pedakakani, Guntur District, AP",
                "coords": {"lat": 16.3422, "lng": 80.4914},
                "is_remote_off_road": True,
                "max_vehicle_access": "two_wheeler",
            },
            "destination": {
                "raw_text": "Vijayawada",
                "resolved_name": "Vijayawada, NTR District, AP",
                "coords": {"lat": 16.5062, "lng": 80.6480},
                "is_remote_off_road": False,
                "max_vehicle_access": "large_truck",
            },
            "deadline_iso": deadline,
            "first_mile_required": True,
            "selected_first_mile": {
                "source": "suggested",
                "option_id": "LM_102",
                "name": "Pedakakani NH-16 Bus Stop",
                "coords": {"lat": 16.3480, "lng": 80.4990},
                "max_vehicle_access": "large_truck",
                "handoff_type": "highway_layby_handoff",
                "lead_time_minutes": 15,
            },
        },
    )
    assert res["submitted"] is True
    assert res["shipment_id"].startswith("SHP_")
    assert res["event_emitted"] == "shipment.validated"
