"""Unit and integration tests for Agent 3: Transporter Discovery Agent."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent3 import models as _agent3_models  # noqa: F401
from app.agent3.config import Agent3Settings
from app.agent3.graph import cancel_and_replace_transporter, run_discovery_pipeline
from app.agent3.models import (
    Quotation,
    ReliabilityMetric,
    Transporter,
    TransporterDocument,
    Vehicle,
)
from app.agent3.schemas import (
    CancelAndReplaceRequest,
    CargoRequirement,
    DiscoveryRequest,
    GeoPoint,
    InboundRawQuote,
)
from app.database import Base, get_db
from app.main import app


REF_NOW = datetime(2026, 11, 27, 10, 0, tzinfo=timezone.utc)


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


def _offline_settings() -> Agent3Settings:
    return Agent3Settings(enable_llm=False, enable_redis=False)


def _add_verified_docs(
    db,
    transporter_id: str,
    vehicle_id: str,
    expired_doc: str | None = None,
    interstate: bool = False,
):
    doc_types = [
        "rc",
        "driving_licence",
        "goods_carriage_permit",
        "fitness_certificate",
        "motor_insurance",
        "puc",
    ]
    if interstate:
        doc_types.append("interstate_permit")

    for dt in doc_types:
        is_exp = dt == expired_doc
        exp_dt = REF_NOW - timedelta(days=5) if is_exp else REF_NOW + timedelta(days=180)
        db.add(
            TransporterDocument(
                document_id=f"DOC_{transporter_id}_{vehicle_id}_{dt}",
                transporter_id=transporter_id,
                vehicle_id=vehicle_id if dt != "driving_licence" else None,
                doc_type=dt,
                document_number=f"NUM_{dt.upper()}_{transporter_id}",
                verified_status="expired" if is_exp else "verified",
                is_self_declared=False,
                expires_at=exp_dt,
            )
        )


def _seed_transporter(
    db,
    tid: str,
    name: str,
    lat: float,
    lng: float,
    vehicle_type: str = "mini_truck",
    body_type: str = "covered",
    payload_kg: float = 1200.0,
    volume_cft: float = 150.0,
    road_class: str = "village_unpaved",
    operator_type: str = "local_owner_driver",
    phone: str = "9848000001",
    reg_no: str = "AP07TX1001",
    expired_doc: str | None = None,
    completed_trips: int = 12,
    history_status: str = "established",
    interstate: bool = False,
):
    db.add(
        Transporter(
            transporter_id=tid,
            name=name,
            operator_type=operator_type,
            source_connector="platform_registry",
            phone_number=phone,
            preferred_language="te",
            home_village_or_town="Pedakakani",
            home_mandal="Pedakakani",
            home_district="Guntur",
            home_state="Andhra Pradesh",
            base_lat=lat,
            base_lng=lng,
            service_radius_km=60.0,
            interstate_permitted=interstate,
            eway_bill_ready=True,
            pod_capabilities=["otp", "photo"],
            verification_status="verified",
            active=True,
        )
    )
    vid = f"VEH_{tid}"
    db.add(
        Vehicle(
            vehicle_id=vid,
            transporter_id=tid,
            registration_number=reg_no,
            vehicle_type=vehicle_type,
            body_type=body_type,
            payload_capacity_kg=payload_kg,
            volume_capacity_cft=volume_cft,
            accepted_cargo_types=["general", "perishable_agri"],
            road_class_capability=road_class,
            max_width_meters=1.8 if road_class == "village_unpaved" else 2.4,
            monsoon_capable=True,
            ghat_capable=True,
            current_lat=lat,
            current_lng=lng,
            active=True,
        )
    )
    _add_verified_docs(db, tid, vid, expired_doc=expired_doc, interstate=interstate)
    db.add(
        ReliabilityMetric(
            transporter_id=tid,
            completed_trips=completed_trips,
            cancelled_trips=0,
            on_time_pickup_rate=0.92 if history_status == "established" else 0.0,
            on_time_delivery_rate=0.90 if history_status == "established" else 0.0,
            completion_rate=0.95 if history_status == "established" else 0.0,
            cancellation_rate=0.05 if history_status == "established" else 0.0,
            avg_response_minutes=8.0,
            history_status=history_status,
        )
    )
    db.commit()
    return vid


@pytest.mark.asyncio
async def test_a_rural_mini_truck_telugu_quote_parsing(db_session):
    """(a) Rural mini-truck discovery with Telugu mixed-language (Tenglish) quote parsing."""
    _seed_transporter(
        db_session,
        tid="TR_RAJU",
        name="Raju Mini Truck",
        lat=16.342,
        lng=80.491,
        vehicle_type="mini_truck",
        phone="9848011111",
        reg_no="AP07TA1111",
    )

    req = DiscoveryRequest(
        reference_id="SHP_TEL_01",
        pickup=GeoPoint(
            lat=16.340,
            lng=80.490,
            village_or_town="Pedakakani",
            mandal="Pedakakani",
            district="Guntur",
            road_class="village_unpaved",
        ),
        destination=GeoPoint(
            lat=16.506,
            lng=80.648,
            village_or_town="Vijayawada",
            mandal="Vijayawada",
            district="NTR",
            road_class="town_hub_road",
        ),
        cargo=CargoRequirement(
            product_type="wooden_table",
            category="general",
            total_weight_kg=350.0,
            total_volume_cft=45.0,
            required_body_type="covered",
        ),
        deadline_iso=(REF_NOW + timedelta(hours=24)).isoformat(),
        reference_time_iso=REF_NOW.isoformat(),
        inbound_quotes=[
            InboundRawQuote(
                transporter_id="TR_RAJU",
                channel="whatsapp",
                language="te",
                raw_text="Nenu mini truck tho 2 hours lo vasthanu, Rs 1800/- loading included, toll extra",
            )
        ],
    )

    res = await run_discovery_pipeline(db_session, req, settings=_offline_settings())
    assert res.status == "verified_options_found"
    assert len(res.shortlists_by_leg) == 1
    primary = res.shortlists_by_leg[0].primary
    assert primary is not None
    assert primary.transporter_id == "TR_RAJU"
    assert primary.total_landed_cost_inr == 1800.0
    assert "loading_unloading" in primary.cost_breakdown.included_components
    assert "tolls" in primary.cost_breakdown.excluded_components
    assert "TR_RAJU" in primary.explanation


@pytest.mark.asyncio
async def test_b_expired_rc_and_insurance_rejection(db_session):
    """(b) Expired RC/insurance rejection."""
    _seed_transporter(
        db_session,
        tid="TR_EXP_RC",
        name="Expired RC Operator",
        lat=16.341,
        lng=80.492,
        phone="9848022221",
        reg_no="AP07TA2221",
        expired_doc="rc",
    )
    _seed_transporter(
        db_session,
        tid="TR_EXP_INS",
        name="Expired Insurance Operator",
        lat=16.343,
        lng=80.493,
        phone="9848022222",
        reg_no="AP07TA2222",
        expired_doc="motor_insurance",
    )

    req = DiscoveryRequest(
        reference_id="SHP_EXP_01",
        pickup=GeoPoint(lat=16.340, lng=80.490, village_or_town="Pedakakani", mandal="Pedakakani", district="Guntur"),
        destination=GeoPoint(lat=16.506, lng=80.648, village_or_town="Vijayawada", mandal="Vijayawada", district="NTR"),
        cargo=CargoRequirement(product_type="rice_bag", total_weight_kg=400.0, total_volume_cft=40.0),
        deadline_iso=(REF_NOW + timedelta(hours=24)).isoformat(),
        reference_time_iso=REF_NOW.isoformat(),
    )

    res = await run_discovery_pipeline(db_session, req, settings=_offline_settings())
    assert res.status == "no_verified_transporter_available"
    assert res.escalation.escalation_required is True
    rejected_map = {r.transporter_id: " ".join(r.reasons) for r in res.rejected_candidates}
    assert "expired" in rejected_map["TR_EXP_RC"].lower()
    assert "expired" in rejected_map["TR_EXP_INS"].lower()


@pytest.mark.asyncio
async def test_c_new_transporter_insufficient_history_handling(db_session):
    """(c) New transporter `insufficient_history` handling (neutral baseline, not penalized)."""
    _seed_transporter(
        db_session,
        tid="TR_NEW_DRIVER",
        name="Srinivas New Ace",
        lat=16.342,
        lng=80.491,
        vehicle_type="tata_ace",
        phone="9848033333",
        reg_no="AP07TA3333",
        completed_trips=1,
        history_status="insufficient_history",
    )

    req = DiscoveryRequest(
        reference_id="SHP_NEW_01",
        pickup=GeoPoint(lat=16.340, lng=80.490, village_or_town="Pedakakani", mandal="Pedakakani", district="Guntur"),
        destination=GeoPoint(lat=16.506, lng=80.648, village_or_town="Vijayawada", mandal="Vijayawada", district="NTR"),
        cargo=CargoRequirement(product_type="pickle_box", total_weight_kg=250.0, total_volume_cft=30.0),
        deadline_iso=(REF_NOW + timedelta(hours=24)).isoformat(),
        reference_time_iso=REF_NOW.isoformat(),
        inbound_quotes=[
            InboundRawQuote(
                transporter_id="TR_NEW_DRIVER",
                raw_text="Tata Ace ready in 1 hour, Rs 1200 all inclusive",
            )
        ],
    )

    res = await run_discovery_pipeline(db_session, req, settings=_offline_settings())
    assert res.status == "verified_options_found"
    primary = res.shortlists_by_leg[0].primary
    assert primary is not None
    assert primary.history_status == "insufficient_history"
    assert primary.reliability_score == _offline_settings().cold_start_baseline_score
    assert any("insufficient_history" in w for w in primary.warnings)


@pytest.mark.asyncio
async def test_d_multi_leg_village_to_city_matching(db_session):
    """(d) Multi-leg village-to-city matching (Village Feeder -> Town Hub -> Regional PTL)."""
    # Leg 1 feeder near Pedakakani village
    _seed_transporter(
        db_session,
        tid="TR_FEEDER",
        name="Village Feeder Ace",
        lat=16.341,
        lng=80.491,
        vehicle_type="tata_ace",
        road_class="village_unpaved",
        phone="9848044441",
        reg_no="AP07TA4441",
    )
    # Leg 2 linehaul PTL near Guntur Transport Nagar Hub
    _seed_transporter(
        db_session,
        tid="TR_PTL_HYD",
        name="Guntur-Hyderabad PTL",
        lat=16.307,
        lng=80.437,
        vehicle_type="eicher_14ft",
        road_class="town_hub_road",
        operator_type="regional_ptl_ftl",
        phone="9848044442",
        reg_no="AP07TA4442",
        interstate=True,
    )

    req = DiscoveryRequest(
        reference_id="SHP_MULTI_01",
        pickup=GeoPoint(
            lat=16.340,
            lng=80.490,
            village_or_town="Pedakakani",
            mandal="Pedakakani",
            district="Guntur",
            state="Andhra Pradesh",
            road_class="village_unpaved",
        ),
        destination=GeoPoint(
            lat=17.432,
            lng=78.554,
            village_or_town="Hyderabad",
            mandal="Uppal",
            district="Medchal-Malkajgiri",
            state="Telangana",
            road_class="town_hub_road",
        ),
        cargo=CargoRequirement(product_type="grain_sack", total_weight_kg=800.0, total_volume_cft=90.0),
        deadline_iso=(REF_NOW + timedelta(hours=36)).isoformat(),
        reference_time_iso=REF_NOW.isoformat(),
        allow_multi_leg=True,
        inbound_quotes=[
            InboundRawQuote(
                transporter_id="TR_FEEDER",
                leg_id="LEG_1",
                raw_text="Tata Ace 2 hours lo, Rs 650",
            ),
            InboundRawQuote(
                transporter_id="TR_PTL_HYD",
                leg_id="LEG_2",
                channel="api",
                raw_text="Eicher 14ft 4 hours, Rs 4800",
            ),
        ],
    )

    res = await run_discovery_pipeline(db_session, req, settings=_offline_settings())
    assert res.is_multi_leg is True
    assert len(res.shortlists_by_leg) == 2
    assert res.status == "verified_options_found"
    assert res.shortlists_by_leg[0].leg.leg_type == "first_mile_feeder"
    assert res.shortlists_by_leg[0].primary.transporter_id == "TR_FEEDER"
    assert res.shortlists_by_leg[1].leg.leg_type == "linehaul_ptl"
    assert res.shortlists_by_leg[1].primary.transporter_id == "TR_PTL_HYD"


@pytest.mark.asyncio
async def test_e_anomalous_quote_flagging(db_session):
    """(e) Anomalous quote flagging (suspiciously low price + high advance demand)."""
    _seed_transporter(
        db_session,
        tid="TR_ANOM",
        name="Suspicious Quote Operator",
        lat=16.342,
        lng=80.491,
        phone="9848055551",
        reg_no="AP07TA5551",
    )
    _seed_transporter(
        db_session,
        tid="TR_NORM",
        name="Normal Quote Operator",
        lat=16.343,
        lng=80.492,
        phone="9848055552",
        reg_no="AP07TA5552",
    )

    req = DiscoveryRequest(
        reference_id="SHP_ANOM_01",
        pickup=GeoPoint(lat=16.340, lng=80.490, village_or_town="Pedakakani", mandal="Pedakakani", district="Guntur"),
        destination=GeoPoint(lat=16.506, lng=80.648, village_or_town="Vijayawada", mandal="Vijayawada", district="NTR"),
        cargo=CargoRequirement(product_type="chilli_bag", total_weight_kg=500.0, total_volume_cft=60.0),
        deadline_iso=(REF_NOW + timedelta(hours=24)).isoformat(),
        reference_time_iso=REF_NOW.isoformat(),
        inbound_quotes=[
            InboundRawQuote(
                transporter_id="TR_ANOM",
                raw_text="Rs 200 only, 80% advance, 1 hour",
            ),
            InboundRawQuote(
                transporter_id="TR_NORM",
                raw_text="Rs 1500, loading included, 2 hours",
            ),
        ],
    )

    res = await run_discovery_pipeline(db_session, req, settings=_offline_settings())
    assert res.escalation.escalation_required is True
    assert any("suspiciously_low_quote" in r or "unusual_advance_demand" in r for r in res.escalation.reasons)
    all_opts = [res.shortlists_by_leg[0].primary] + res.shortlists_by_leg[0].backups
    anom_opt = next(o for o in all_opts if o.transporter_id == "TR_ANOM")
    assert anom_opt.anomaly_report.is_anomalous is True
    assert anom_opt.anomaly_report.requires_human_review is True


@pytest.mark.asyncio
async def test_f_transporter_cancellation_auto_replacement(db_session):
    """(f) Transporter cancellation auto-replacement: penalizes reliability and selects backup."""
    _seed_transporter(
        db_session,
        tid="TR_PRIMARY",
        name="Primary Canceller",
        lat=16.341,
        lng=80.491,
        phone="9848066661",
        reg_no="AP07TA6661",
    )
    _seed_transporter(
        db_session,
        tid="TR_BACKUP",
        name="Reliable Backup",
        lat=16.343,
        lng=80.493,
        phone="9848066662",
        reg_no="AP07TA6662",
    )

    base_req = DiscoveryRequest(
        reference_id="SHP_CANCEL_01",
        pickup=GeoPoint(lat=16.340, lng=80.490, village_or_town="Pedakakani", mandal="Pedakakani", district="Guntur"),
        destination=GeoPoint(lat=16.506, lng=80.648, village_or_town="Vijayawada", mandal="Vijayawada", district="NTR"),
        cargo=CargoRequirement(product_type="wooden_chair", total_weight_kg=300.0, total_volume_cft=40.0),
        deadline_iso=(REF_NOW + timedelta(hours=24)).isoformat(),
        reference_time_iso=REF_NOW.isoformat(),
        inbound_quotes=[
            InboundRawQuote(transporter_id="TR_PRIMARY", raw_text="Rs 1400, 1 hour"),
            InboundRawQuote(transporter_id="TR_BACKUP", raw_text="Rs 1600, 2 hours"),
        ],
    )

    first_run = await run_discovery_pipeline(db_session, base_req, settings=_offline_settings())
    assert first_run.shortlists_by_leg[0].primary.transporter_id == "TR_PRIMARY"

    replacement = await cancel_and_replace_transporter(
        db_session,
        CancelAndReplaceRequest(
            discovery_run_id=first_run.run_id,
            cancelled_transporter_id="TR_PRIMARY",
            cancellation_reason="Vehicle breakdown before pickup",
            original_request=base_req,
        ),
        settings=_offline_settings(),
    )

    assert replacement.request_type == "cancellation_replacement"
    assert replacement.status == "verified_options_found"
    assert replacement.shortlists_by_leg[0].primary.transporter_id == "TR_BACKUP"

    rel = db_session.get(ReliabilityMetric, "TR_PRIMARY")
    assert rel is not None
    assert rel.cancelled_trips == 1
    assert rel.last_cancellation_reason == "Vehicle breakdown before pickup"
    cancelled_quotes = (
        db_session.query(Quotation)
        .filter(Quotation.discovery_run_id == first_run.run_id, Quotation.transporter_id == "TR_PRIMARY")
        .all()
    )
    assert all(q.status == "cancelled" for q in cancelled_quotes)


def test_fastapi_endpoints(db_session):
    """Verify FastAPI endpoints: /agent3/discover, /agent3/quotes/inbound, /agent3/operator/quote."""
    _seed_transporter(
        db_session,
        tid="TR_API_01",
        name="API Test Transporter",
        lat=16.341,
        lng=80.491,
        phone="9848077771",
        reg_no="AP07TA7771",
    )

    def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        client = TestClient(app)
        discover_resp = client.post(
            "/agent3/discover",
            json={
                "reference_id": "SHP_API_01",
                "pickup": {
                    "lat": 16.340,
                    "lng": 80.490,
                    "village_or_town": "Pedakakani",
                    "mandal": "Pedakakani",
                    "district": "Guntur",
                },
                "destination": {
                    "lat": 16.506,
                    "lng": 80.648,
                    "village_or_town": "Vijayawada",
                    "mandal": "Vijayawada",
                    "district": "NTR",
                },
                "cargo": {
                    "product_type": "rice_bag",
                    "total_weight_kg": 300.0,
                    "total_volume_cft": 35.0,
                },
                "deadline_iso": (REF_NOW + timedelta(hours=24)).isoformat(),
                "reference_time_iso": REF_NOW.isoformat(),
                "inbound_quotes": [
                    {
                        "transporter_id": "TR_API_01",
                        "raw_text": "Rs 1500, 2 hours, loading included",
                    }
                ],
            },
        )
        assert discover_resp.status_code == 200
        run_id = discover_resp.json()["run_id"]

        inbound_resp = client.post(
            "/agent3/quotes/inbound",
            json={
                "discovery_run_id": run_id,
                "quote": {
                    "transporter_id": "TR_API_01",
                    "channel": "whatsapp",
                    "language": "te",
                    "raw_text": "Rs 1450 repu morning",
                },
            },
        )
        assert inbound_resp.status_code == 200
        assert inbound_resp.json()["total_landed_cost_inr"] == 1450.0

        op_resp = client.post(
            "/agent3/operator/quote",
            json={
                "discovery_run_id": run_id,
                "transporter_id": "TR_API_01",
                "vehicle_id": "VEH_TR_API_01",
                "quoted_base_price_inr": 1400.0,
                "pickup_eta_iso": (REF_NOW + timedelta(hours=3)).isoformat(),
                "inclusions": ["loading_unloading"],
                "exclusions": ["tolls"],
                "operator_id": "OP_01",
                "notes": "Confirmed over phone",
            },
        )
        assert op_resp.status_code == 200
        assert op_resp.json()["entered_by"] == "OP_01"
    finally:
        app.dependency_overrides.clear()
