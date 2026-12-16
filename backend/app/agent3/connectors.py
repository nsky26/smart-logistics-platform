"""Pluggable transporter source connectors (Platform DB, Brokers, 3PL, ONDC)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from sqlalchemy.orm import Session, joinedload

from app.agent3.models import Transporter


class TransporterSourceConnector(ABC):
    """Abstract adapter interface for discovering candidate transporters."""

    source_name: str

    @abstractmethod
    async def search_candidates(
        self,
        db: Session,
        origin_lat: float,
        origin_lng: float,
        radius_km: float,
        dest_lat: float,
        dest_lng: float,
    ) -> list[dict[str, Any]]:
        """Return candidate transporter+vehicle+document+reliability dicts."""


def _serialize_transporter(t: Transporter) -> list[dict[str, Any]]:
    docs = [
        {
            "document_id": d.document_id,
            "vehicle_id": d.vehicle_id,
            "doc_type": d.doc_type,
            "document_number": d.document_number,
            "verified_status": d.verified_status,
            "is_self_declared": d.is_self_declared,
            "expires_at": d.expires_at.isoformat() if d.expires_at else None,
        }
        for d in t.documents
    ]
    rel = t.reliability
    rel_dict = (
        {
            "completed_trips": rel.completed_trips,
            "cancelled_trips": rel.cancelled_trips,
            "on_time_pickup_rate": rel.on_time_pickup_rate,
            "on_time_delivery_rate": rel.on_time_delivery_rate,
            "completion_rate": rel.completion_rate,
            "cancellation_rate": rel.cancellation_rate,
            "damage_complaint_count": rel.damage_complaint_count,
            "avg_response_minutes": rel.avg_response_minutes,
            "history_status": rel.history_status,
        }
        if rel
        else {
            "completed_trips": 0,
            "cancelled_trips": 0,
            "on_time_pickup_rate": 0.0,
            "on_time_delivery_rate": 0.0,
            "completion_rate": 0.0,
            "cancellation_rate": 0.0,
            "damage_complaint_count": 0,
            "avg_response_minutes": 0.0,
            "history_status": "insufficient_history",
        }
    )

    records: list[dict[str, Any]] = []
    for v in t.vehicles:
        if not v.active:
            continue
        records.append(
            {
                "transporter_id": t.transporter_id,
                "transporter_name": t.name,
                "operator_type": t.operator_type,
                "source_connector": t.source_connector,
                "phone_number": t.phone_number,
                "whatsapp_number": t.whatsapp_number,
                "preferred_language": t.preferred_language,
                "home_village_or_town": t.home_village_or_town,
                "home_mandal": t.home_mandal,
                "home_district": t.home_district,
                "home_state": t.home_state,
                "base_lat": t.base_lat,
                "base_lng": t.base_lng,
                "service_radius_km": t.service_radius_km,
                "corridors_served": list(t.corridors_served or []),
                "interstate_permitted": t.interstate_permitted,
                "gstin": t.gstin,
                "eway_bill_ready": t.eway_bill_ready,
                "pod_capabilities": list(t.pod_capabilities or []),
                "verification_status": t.verification_status,
                "duplicate_flag": t.duplicate_flag,
                "duplicate_reason": t.duplicate_reason,
                "vehicle_id": v.vehicle_id,
                "registration_number": v.registration_number,
                "vehicle_type": v.vehicle_type,
                "body_type": v.body_type,
                "payload_capacity_kg": v.payload_capacity_kg,
                "volume_capacity_cft": v.volume_capacity_cft,
                "accepted_cargo_types": list(v.accepted_cargo_types or []),
                "prohibited_cargo_types": list(v.prohibited_cargo_types or []),
                "road_class_capability": v.road_class_capability,
                "max_width_meters": v.max_width_meters,
                "monsoon_capable": v.monsoon_capable,
                "ghat_capable": v.ghat_capable,
                "current_lat": v.current_lat if v.current_lat is not None else t.base_lat,
                "current_lng": v.current_lng if v.current_lng is not None else t.base_lng,
                "is_backhaul_available": v.is_backhaul_available,
                "backhaul_corridor": v.backhaul_corridor,
                "documents": [d for d in docs if d["vehicle_id"] in (None, v.vehicle_id)],
                "reliability": rel_dict,
            }
        )
    return records


class PlatformRegistryConnector(TransporterSourceConnector):
    """Queries platform-registered local transporters, fleets, and brokers in DB."""

    source_name = "platform_registry"

    async def search_candidates(
        self,
        db: Session,
        origin_lat: float,
        origin_lng: float,
        radius_km: float,
        dest_lat: float,
        dest_lng: float,
    ) -> list[dict[str, Any]]:
        rows = (
            db.query(Transporter)
            .options(
                joinedload(Transporter.vehicles),
                joinedload(Transporter.documents),
                joinedload(Transporter.reliability),
            )
            .filter(Transporter.active.is_(True))
            .all()
        )
        results: list[dict[str, Any]] = []
        for t in rows:
            results.extend(_serialize_transporter(t))
        return results


class ExternalAdapterConnector(TransporterSourceConnector):
    """Pluggable connector for 3PL APIs, PTL/FTL networks, and ONDC LSPs.

    External partners registered in `transporters` with matching `source_connector`
    are queried via PlatformRegistryConnector; this adapter provides the hook for
    live HTTP/Beckn discovery without ever fabricating vehicles or quotes.
    """

    def __init__(self, source_name: str):
        self.source_name = source_name

    async def search_candidates(
        self,
        db: Session,
        origin_lat: float,
        origin_lng: float,
        radius_km: float,
        dest_lat: float,
        dest_lng: float,
    ) -> list[dict[str, Any]]:
        # Live external HTTP calls would execute here when partner API keys are configured.
        # Returning [] ensures no fabricated vehicles are ever injected.
        return []


def get_default_connectors() -> list[TransporterSourceConnector]:
    return [
        PlatformRegistryConnector(),
        ExternalAdapterConnector("local_broker_network"),
        ExternalAdapterConnector("regional_ptl_3pl"),
        ExternalAdapterConnector("ondc_beckn_lsp"),
    ]
