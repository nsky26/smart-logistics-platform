"""Deterministic Telemetry, Geofencing & GPS Signal-Loss Tracker for Agent 7."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.agent4.models import RouteRecord
from app.agent7.models import TrackingAlertRecord, VehicleTelemetryRecord
from app.agent7.schemas import (
    PlannedStopRef,
    StalenessCheckRequest,
    TelemetryPingRequest,
    TelemetryStatusResponse,
    TrackingAlertOut,
)
from app.database import haversine_km


def _parse_iso(iso_str: str) -> datetime:
    dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def process_telemetry_ping(
    ping: TelemetryPingRequest,
    db: Optional[Session] = None,
) -> TelemetryStatusResponse:
    """Ingest a live GPS ping, check geofence arrival & corridor deviation, and persist."""
    stops = list(ping.planned_stops)
    if not stops and db is not None:
        route_rec = db.get(RouteRecord, ping.route_id)
        if route_rec is not None:
            stops = [
                PlannedStopRef(
                    stop_id=s.stop_id,
                    location_name=s.location_name,
                    lat=s.lat,
                    lng=s.lng,
                )
                for s in route_rec.stops
            ]

    nearest_stop: Optional[PlannedStopRef] = None
    nearest_dist: Optional[float] = None
    if stops:
        nearest_stop = min(stops, key=lambda s: haversine_km(ping.lat, ping.lng, s.lat, s.lng))
        nearest_dist = haversine_km(ping.lat, ping.lng, nearest_stop.lat, nearest_stop.lng)

    alerts: list[TrackingAlertOut] = []
    trigger_a4 = False
    trigger_a6 = False

    if ping.speed_kmph > 110.0:
        alerts.append(
            TrackingAlertOut(
                alert_id=f"ALT_{uuid.uuid4().hex[:8].upper()}",
                alert_type="gps_speed_anomaly",
                severity="warning",
                message=f"Reported speed {ping.speed_kmph:.1f} km/h exceeds rural/commercial vehicle threshold (110 km/h); possible GPS glitch.",
                recommended_action="verify_gps_telemetry",
            )
        )

    if nearest_stop is not None and nearest_dist is not None:
        if nearest_dist <= 1.0:
            alerts.append(
                TrackingAlertOut(
                    alert_id=f"ALT_{uuid.uuid4().hex[:8].upper()}",
                    alert_type="geofence_arrival",
                    severity="info",
                    message=f"Vehicle {ping.vehicle_id} arrived within {nearest_dist:.2f} km of {nearest_stop.location_name}.",
                    recommended_action="mark_stop_arrived",
                )
            )
        elif nearest_dist > ping.deviation_threshold_km:
            trigger_a4 = True
            trigger_a6 = True
            alerts.append(
                TrackingAlertOut(
                    alert_id=f"ALT_{uuid.uuid4().hex[:8].upper()}",
                    alert_type="route_deviation",
                    severity="warning",
                    message=(
                        f"Vehicle {ping.vehicle_id} is {nearest_dist:.1f} km from nearest planned stop "
                        f"({nearest_stop.location_name}), exceeding {ping.deviation_threshold_km} km threshold."
                    ),
                    recommended_action="trigger_agent4_reoptimize",
                )
            )

    if db is not None:
        db.add(
            VehicleTelemetryRecord(
                ping_id=f"PNG_{uuid.uuid4().hex[:8].upper()}",
                route_id=ping.route_id,
                vehicle_id=ping.vehicle_id,
                lat=ping.lat,
                lng=ping.lng,
                speed_kmph=ping.speed_kmph,
                location_status="live",
                nearest_stop_id=nearest_stop.stop_id if nearest_stop else None,
                distance_to_nearest_stop_km=nearest_dist,
                ping_timestamp_iso=ping.timestamp_iso,
            )
        )
        for a in alerts:
            db.add(
                TrackingAlertRecord(
                    alert_id=a.alert_id,
                    route_id=ping.route_id,
                    vehicle_id=ping.vehicle_id,
                    alert_type=a.alert_type,
                    severity=a.severity,
                    message=a.message,
                    recommended_action=a.recommended_action,
                )
            )
        route_rec = db.get(RouteRecord, ping.route_id)
        if route_rec is not None:
            route_rec.location_status = "live"
            route_rec.last_known_lat = ping.lat
            route_rec.last_known_lng = ping.lng
        db.commit()

    return TelemetryStatusResponse(
        route_id=ping.route_id,
        vehicle_id=ping.vehicle_id,
        location_status="live",
        last_known_location={
            "lat": ping.lat,
            "lng": ping.lng,
            "speed_kmph": ping.speed_kmph,
            "timestamp_iso": ping.timestamp_iso,
        },
        nearest_stop_id=nearest_stop.stop_id if nearest_stop else None,
        nearest_stop_name=nearest_stop.location_name if nearest_stop else None,
        distance_to_nearest_stop_km=nearest_dist,
        alerts=alerts,
        trigger_agent4_reoptimize=trigger_a4,
        trigger_agent6_alert=trigger_a6,
    )


def check_route_gps_staleness(
    route_id: str,
    req: StalenessCheckRequest,
    db: Session,
) -> TelemetryStatusResponse:
    """Detect GPS signal loss without falsely assuming stoppage or deviation."""
    latest_ping = (
        db.query(VehicleTelemetryRecord)
        .filter(VehicleTelemetryRecord.route_id == route_id)
        .order_by(VehicleTelemetryRecord.ping_timestamp_iso.desc(), VehicleTelemetryRecord.created_at.desc())
        .first()
    )

    if latest_ping is None:
        return TelemetryStatusResponse(
            route_id=route_id,
            vehicle_id="UNKNOWN",
            location_status="unknown",
            last_known_location=None,
            alerts=[],
        )

    cur_dt = _parse_iso(req.current_time_iso)
    ping_dt = _parse_iso(latest_ping.ping_timestamp_iso)
    elapsed_sec = (cur_dt - ping_dt).total_seconds()

    if elapsed_sec > req.stale_threshold_seconds:
        alert = TrackingAlertOut(
            alert_id=f"ALT_{uuid.uuid4().hex[:8].upper()}",
            alert_type="gps_signal_loss",
            severity="warning",
            message=(
                f"No GPS ping for {int(elapsed_sec)}s (threshold {req.stale_threshold_seconds}s). "
                "Retaining last_known_location with location_status='stale'; keeping last confirmed route active."
            ),
            recommended_action="notify_agent4_stale_gps",
        )
        db.add(
            TrackingAlertRecord(
                alert_id=alert.alert_id,
                route_id=route_id,
                vehicle_id=latest_ping.vehicle_id,
                alert_type=alert.alert_type,
                severity=alert.severity,
                message=alert.message,
                recommended_action=alert.recommended_action,
            )
        )
        route_rec = db.get(RouteRecord, route_id)
        if route_rec is not None:
            route_rec.location_status = "stale"
        db.commit()
        return TelemetryStatusResponse(
            route_id=route_id,
            vehicle_id=latest_ping.vehicle_id,
            location_status="stale",
            last_known_location={
                "lat": latest_ping.lat,
                "lng": latest_ping.lng,
                "timestamp_iso": latest_ping.ping_timestamp_iso,
            },
            nearest_stop_id=latest_ping.nearest_stop_id,
            distance_to_nearest_stop_km=latest_ping.distance_to_nearest_stop_km,
            alerts=[alert],
            trigger_agent4_reoptimize=False,
            trigger_agent6_alert=True,
        )

    return TelemetryStatusResponse(
        route_id=route_id,
        vehicle_id=latest_ping.vehicle_id,
        location_status="live",
        last_known_location={
            "lat": latest_ping.lat,
            "lng": latest_ping.lng,
            "timestamp_iso": latest_ping.ping_timestamp_iso,
        },
        nearest_stop_id=latest_ping.nearest_stop_id,
        distance_to_nearest_stop_km=latest_ping.distance_to_nearest_stop_km,
        alerts=[],
    )
