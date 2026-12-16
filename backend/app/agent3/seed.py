"""Idempotent seed data for Agent 3 transporters, vehicles, documents, and metrics."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session

from app.agent3.models import (
    ReliabilityMetric,
    Transporter,
    TransporterDocument,
    Vehicle,
)


def seed_agent3_data(db: Session) -> None:
    """Seed sample verified rural/regional transporters if none exist."""
    if db.query(Transporter).first() is not None:
        return

    now = datetime.now(timezone.utc)
    future = now + timedelta(days=365)

    sample_transporters = [
        {
            "transporter_id": "TR_RAJU_01",
            "name": "Raju Rural Mini-Trucks",
            "operator_type": "local_owner_driver",
            "phone_number": "+91-9848011101",
            "preferred_language": "te",
            "home_village_or_town": "Pedakakani",
            "home_mandal": "Pedakakani",
            "home_district": "Guntur",
            "home_state": "Andhra Pradesh",
            "base_lat": 16.342,
            "base_lng": 80.491,
            "service_radius_km": 60.0,
            "interstate_permitted": False,
            "eway_bill_ready": True,
            "vehicle_id": "VEH_RAJU_01",
            "reg_no": "AP07TA1101",
            "vehicle_type": "mini_truck",
            "body_type": "covered",
            "payload_kg": 1200.0,
            "volume_cft": 140.0,
            "road_class": "village_unpaved",
            "completed_trips": 24,
            "history_status": "established",
        },
        {
            "transporter_id": "TR_SRINIVAS_02",
            "name": "Srinivas New Tata Ace",
            "operator_type": "local_owner_driver",
            "phone_number": "+91-9848011102",
            "preferred_language": "te",
            "home_village_or_town": "Tenali",
            "home_mandal": "Tenali",
            "home_district": "Guntur",
            "home_state": "Andhra Pradesh",
            "base_lat": 16.243,
            "base_lng": 80.640,
            "service_radius_km": 55.0,
            "interstate_permitted": False,
            "eway_bill_ready": True,
            "vehicle_id": "VEH_SRINIVAS_02",
            "reg_no": "AP07TA1102",
            "vehicle_type": "tata_ace",
            "body_type": "covered",
            "payload_kg": 850.0,
            "volume_cft": 95.0,
            "road_class": "village_unpaved",
            "completed_trips": 1,
            "history_status": "insufficient_history",
        },
        {
            "transporter_id": "TR_GUNTUR_PTL_03",
            "name": "Guntur-Hyderabad PTL Express",
            "operator_type": "regional_ptl_ftl",
            "phone_number": "+91-9848011103",
            "preferred_language": "en",
            "home_village_or_town": "Guntur",
            "home_mandal": "Guntur",
            "home_district": "Guntur",
            "home_state": "Andhra Pradesh",
            "base_lat": 16.307,
            "base_lng": 80.437,
            "service_radius_km": 350.0,
            "interstate_permitted": True,
            "eway_bill_ready": True,
            "vehicle_id": "VEH_GUNTUR_03",
            "reg_no": "AP07TB2203",
            "vehicle_type": "eicher_14ft",
            "body_type": "covered",
            "payload_kg": 4000.0,
            "volume_cft": 450.0,
            "road_class": "town_hub_road",
            "completed_trips": 48,
            "history_status": "established",
        },
    ]

    doc_types = [
        "rc",
        "driving_licence",
        "goods_carriage_permit",
        "fitness_certificate",
        "motor_insurance",
        "puc",
    ]

    for item in sample_transporters:
        tid = item["transporter_id"]
        vid = item["vehicle_id"]
        db.add(
            Transporter(
                transporter_id=tid,
                name=item["name"],
                operator_type=item["operator_type"],
                source_connector="platform_registry",
                phone_number=item["phone_number"],
                preferred_language=item["preferred_language"],
                home_village_or_town=item["home_village_or_town"],
                home_mandal=item["home_mandal"],
                home_district=item["home_district"],
                home_state=item["home_state"],
                base_lat=item["base_lat"],
                base_lng=item["base_lng"],
                service_radius_km=item["service_radius_km"],
                interstate_permitted=item["interstate_permitted"],
                eway_bill_ready=item["eway_bill_ready"],
                pod_capabilities=["otp", "photo"],
                verification_status="verified",
                active=True,
            )
        )
        db.add(
            Vehicle(
                vehicle_id=vid,
                transporter_id=tid,
                registration_number=item["reg_no"],
                vehicle_type=item["vehicle_type"],
                body_type=item["body_type"],
                payload_capacity_kg=item["payload_kg"],
                volume_capacity_cft=item["volume_cft"],
                accepted_cargo_types=["general", "perishable_agri"],
                road_class_capability=item["road_class"],
                max_width_meters=1.8 if item["road_class"] == "village_unpaved" else 2.4,
                monsoon_capable=True,
                ghat_capable=True,
                current_lat=item["base_lat"],
                current_lng=item["base_lng"],
                active=True,
            )
        )
        t_docs = list(doc_types)
        if item["interstate_permitted"]:
            t_docs.append("interstate_permit")
        for dt in t_docs:
            db.add(
                TransporterDocument(
                    document_id=f"DOC_{tid}_{dt}",
                    transporter_id=tid,
                    vehicle_id=vid if dt != "driving_licence" else None,
                    doc_type=dt,
                    document_number=f"{dt.upper()}_{tid}",
                    verified_status="verified",
                    is_self_declared=False,
                    expires_at=future,
                )
            )
        db.add(
            ReliabilityMetric(
                transporter_id=tid,
                completed_trips=item["completed_trips"],
                cancelled_trips=0,
                on_time_pickup_rate=0.92 if item["history_status"] == "established" else 0.0,
                on_time_delivery_rate=0.90 if item["history_status"] == "established" else 0.0,
                completion_rate=0.96 if item["history_status"] == "established" else 0.0,
                cancellation_rate=0.04 if item["history_status"] == "established" else 0.0,
                avg_response_minutes=7.0,
                history_status=item["history_status"],
            )
        )

    db.commit()
