"""FastAPI router for Agent 7: Live Vehicle Tracking & Telemetry Agent."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.agent7.models import TrackingAlertRecord, VehicleTelemetryRecord
from app.agent7.schemas import (
    StalenessCheckRequest,
    TelemetryPingRequest,
    TelemetryStatusResponse,
)
from app.agent7.tracker import check_route_gps_staleness, process_telemetry_ping
from app.database import get_db

router = APIRouter(prefix="/agent7", tags=["Agent 7: Live Vehicle Tracking"])


@router.post("/telemetry", response_model=TelemetryStatusResponse)
def ingest_telemetry(
    payload: TelemetryPingRequest,
    db: Session = Depends(get_db),
) -> TelemetryStatusResponse:
    """Ingest live vehicle GPS ping and detect geofence arrivals or corridor deviations."""
    return process_telemetry_ping(payload, db=db)


@router.post("/check-staleness/{route_id}", response_model=TelemetryStatusResponse)
def check_staleness(
    route_id: str,
    payload: StalenessCheckRequest,
    db: Session = Depends(get_db),
) -> TelemetryStatusResponse:
    """Evaluate GPS signal-loss staleness for an active route."""
    return check_route_gps_staleness(route_id, payload, db=db)


@router.get("/routes/{route_id}/status")
def get_route_tracking_status(
    route_id: str,
    db: Session = Depends(get_db),
) -> dict:
    """Return latest telemetry ping and recent tracking alerts for a route."""
    latest = (
        db.query(VehicleTelemetryRecord)
        .filter(VehicleTelemetryRecord.route_id == route_id)
        .order_by(VehicleTelemetryRecord.created_at.desc())
        .first()
    )
    alerts = (
        db.query(TrackingAlertRecord)
        .filter(TrackingAlertRecord.route_id == route_id)
        .order_by(TrackingAlertRecord.created_at.desc())
        .limit(20)
        .all()
    )
    return {
        "route_id": route_id,
        "latest_ping": {
            "ping_id": latest.ping_id,
            "vehicle_id": latest.vehicle_id,
            "lat": latest.lat,
            "lng": latest.lng,
            "speed_kmph": latest.speed_kmph,
            "location_status": latest.location_status,
            "timestamp_iso": latest.ping_timestamp_iso,
        }
        if latest
        else None,
        "alerts": [
            {
                "alert_id": a.alert_id,
                "alert_type": a.alert_type,
                "severity": a.severity,
                "message": a.message,
                "recommended_action": a.recommended_action,
            }
            for a in alerts
        ],
    }
