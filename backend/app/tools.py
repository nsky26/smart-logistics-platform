"""The 7 Agent 1 tools with pure DB-backed implementations and LangChain tool wrappers."""

from __future__ import annotations

import logging
import random
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import haversine_km
from app.models import BusinessProfile, EventOutbox, LandmarkPOI, ShipmentRecord
from app.schemas import (
    Coordinates,
    ExcludedMode,
    FirstMileOption,
    ValidatedShipmentPayload,
)

logger = logging.getLogger("agent1.tools")

# Rural cargo lookup table: per-unit (weight_kg, volume_cft, canonical_name, default_unit)
CARGO_LOOKUP_TABLE: dict[str, tuple[float, float, str, str]] = {
    "wooden_table": (22.0, 12.0, "wooden_table", "pieces"),
    "table": (22.0, 12.0, "wooden_table", "pieces"),
    "tables": (22.0, 12.0, "wooden_table", "pieces"),
    "balla": (22.0, 12.0, "wooden_table", "pieces"),
    "wooden_chair": (7.5, 4.0, "wooden_chair", "pieces"),
    "chair": (7.5, 4.0, "wooden_chair", "pieces"),
    "chairs": (7.5, 4.0, "wooden_chair", "pieces"),
    "kurchi": (7.5, 4.0, "wooden_chair", "pieces"),
    "pickle_box": (12.0, 1.2, "pickle_box", "boxes"),
    "pickle": (12.0, 1.2, "pickle_box", "boxes"),
    "avakaya": (12.0, 1.2, "pickle_box", "boxes"),
    "grain_sack": (50.0, 2.8, "grain_sack", "sacks"),
    "rice_bag": (25.0, 1.5, "rice_bag", "bags"),
    "biyyam": (25.0, 1.5, "rice_bag", "bags"),
    "paddy": (50.0, 2.8, "grain_sack", "sacks"),
    "packaged_food": (8.0, 1.0, "packaged_food", "cartons"),
    "snacks": (6.0, 0.9, "packaged_food", "cartons"),
    "chilli_bag": (30.0, 3.2, "chilli_bag", "bags"),
    "mirchi": (30.0, 3.2, "chilli_bag", "bags"),
    "cotton_bale": (45.0, 6.0, "cotton_bale", "bales"),
    "handloom_bundle": (15.0, 2.0, "handloom_bundle", "bundles"),
}

# Rural AP / Telangana gazetteer for fast deterministic resolution
LOCATION_GAZETTEER: dict[str, dict[str, Any]] = {
    "pedakakani": {
        "resolved_name": "Pedakakani, Guntur District, AP",
        "village_or_town": "Pedakakani",
        "mandal": "Pedakakani",
        "district": "Guntur",
        "state": "Andhra Pradesh",
        "lat": 16.3422,
        "lng": 80.4914,
        "is_remote_off_road": True,
        "max_vehicle_access": "two_wheeler",
    },
    "guntur": {
        "resolved_name": "Guntur City, Guntur District, AP",
        "village_or_town": "Guntur",
        "mandal": "Guntur",
        "district": "Guntur",
        "state": "Andhra Pradesh",
        "lat": 16.3067,
        "lng": 80.4365,
        "is_remote_off_road": False,
        "max_vehicle_access": "large_truck",
    },
    "vijayawada": {
        "resolved_name": "Vijayawada, NTR District, AP",
        "village_or_town": "Vijayawada",
        "mandal": "Vijayawada",
        "district": "NTR",
        "state": "Andhra Pradesh",
        "lat": 16.5062,
        "lng": 80.6480,
        "is_remote_off_road": False,
        "max_vehicle_access": "large_truck",
    },
    "tenali": {
        "resolved_name": "Tenali, Guntur District, AP",
        "village_or_town": "Tenali",
        "mandal": "Tenali",
        "district": "Guntur",
        "state": "Andhra Pradesh",
        "lat": 16.2428,
        "lng": 80.6400,
        "is_remote_off_road": False,
        "max_vehicle_access": "auto_or_mini_truck",
    },
    "mangalagiri": {
        "resolved_name": "Mangalagiri, Guntur District, AP",
        "village_or_town": "Mangalagiri",
        "mandal": "Mangalagiri",
        "district": "Guntur",
        "state": "Andhra Pradesh",
        "lat": 16.4307,
        "lng": 80.5680,
        "is_remote_off_road": False,
        "max_vehicle_access": "large_truck",
    },
    "amaravati": {
        "resolved_name": "Amaravati, Palnadu District, AP",
        "village_or_town": "Amaravati",
        "mandal": "Amaravati",
        "district": "Palnadu",
        "state": "Andhra Pradesh",
        "lat": 16.5730,
        "lng": 80.3575,
        "is_remote_off_road": False,
        "max_vehicle_access": "auto_or_mini_truck",
    },
    "hyderabad": {
        "resolved_name": "Hyderabad, Telangana",
        "village_or_town": "Hyderabad",
        "mandal": "Hyderabad",
        "district": "Hyderabad",
        "state": "Telangana",
        "lat": 17.3850,
        "lng": 78.4867,
        "is_remote_off_road": False,
        "max_vehicle_access": "large_truck",
    },
    "narasaraopet": {
        "resolved_name": "Narasaraopet, Palnadu District, AP",
        "village_or_town": "Narasaraopet",
        "mandal": "Narasaraopet",
        "district": "Palnadu",
        "state": "Andhra Pradesh",
        "lat": 16.2347,
        "lng": 80.0490,
        "is_remote_off_road": False,
        "max_vehicle_access": "large_truck",
    },
    "ongole": {
        "resolved_name": "Ongole, Prakasam District, AP",
        "village_or_town": "Ongole",
        "mandal": "Ongole",
        "district": "Prakasam",
        "state": "Andhra Pradesh",
        "lat": 15.5057,
        "lng": 80.0499,
        "is_remote_off_road": False,
        "max_vehicle_access": "large_truck",
    },
    "tirupati": {
        "resolved_name": "Tirupati, Tirupati District, AP",
        "village_or_town": "Tirupati",
        "mandal": "Tirupati",
        "district": "Tirupati",
        "state": "Andhra Pradesh",
        "lat": 13.6288,
        "lng": 79.4192,
        "is_remote_off_road": False,
        "max_vehicle_access": "large_truck",
    },
}


def get_business_profile(db: Session, business_id: str) -> dict[str, Any]:
    """Tool 1: Return saved workshop address, coords, preferred landmark, and usual product type."""
    biz = db.get(BusinessProfile, business_id)
    if not biz:
        return {
            "found": False,
            "business_id": business_id,
            "error": f"Business profile '{business_id}' not found",
        }
    return {
        "found": True,
        "business_id": biz.business_id,
        "business_name": biz.business_name,
        "owner_name": biz.owner_name,
        "phone": biz.phone,
        "address_line": biz.address_line,
        "village_or_town": biz.village_or_town,
        "mandal": biz.mandal,
        "district": biz.district,
        "state": biz.state,
        "coords": {"lat": biz.lat, "lng": biz.lng},
        "is_remote_off_road": biz.is_remote_off_road,
        "max_vehicle_access": biz.max_vehicle_access,
        "preferred_landmark_id": biz.preferred_landmark_id,
        "usual_product_type": biz.usual_product_type,
    }


def estimate_cargo_specs(
    product_type: str,
    quantity: float = 1.0,
    unit: str = "pieces",
) -> dict[str, Any]:
    """Tool 2: Estimate weight_kg and volume_cft using rural cargo lookup table + fallback."""
    norm = re.sub(r"[^a-z0-9]+", "_", product_type.lower()).strip("_")
    qty = max(float(quantity or 1.0), 0.1)

    matched = None
    for key, specs in CARGO_LOOKUP_TABLE.items():
        if key == norm or key in norm or norm in key:
            matched = specs
            break

    if matched:
        unit_weight, unit_vol, canonical, default_unit = matched
        source = "lookup_table"
    else:
        # Heuristic fallback when product isn't in lookup table
        canonical = norm or "general_cargo"
        default_unit = unit or "pieces"
        unit_weight = 10.0
        unit_vol = 2.0
        source = "llm_estimate"

    # Handle explicit kg unit
    if unit and unit.lower() in {"kg", "kgs", "kilogram", "kilograms"}:
        total_weight = round(qty, 2)
        total_vol = round(qty * 0.12, 2)
    else:
        total_weight = round(unit_weight * qty, 2)
        total_vol = round(unit_vol * qty, 2)

    return {
        "product_type": canonical,
        "quantity": qty,
        "unit": unit or default_unit,
        "weight_kg": total_weight,
        "volume_cft": total_vol,
        "estimation_source": source,
    }


def resolve_location(
    text: str,
    device_gps: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Tool 3: Resolve village/mandal/district + GPS (accounting for accuracy_meters and is_at_pickup_location)."""
    clean = (text or "").strip().lower()
    matched_loc: Optional[dict[str, Any]] = None

    for key, loc in LOCATION_GAZETTEER.items():
        if key in clean:
            matched_loc = dict(loc)
            break

    use_gps = False
    if device_gps:
        lat = device_gps.get("lat")
        lng = device_gps.get("lng")
        acc = float(device_gps.get("accuracy_meters", 50.0))
        at_pickup = bool(device_gps.get("is_at_pickup_location", True))
        if lat is not None and lng is not None and at_pickup and acc <= 200.0:
            use_gps = True

    if matched_loc:
        lat = float(device_gps["lat"]) if use_gps else matched_loc["lat"]
        lng = float(device_gps["lng"]) if use_gps else matched_loc["lng"]
        return {
            "resolved": True,
            "raw_text": text,
            "resolved_name": matched_loc["resolved_name"],
            "village_or_town": matched_loc["village_or_town"],
            "mandal": matched_loc["mandal"],
            "district": matched_loc["district"],
            "state": matched_loc["state"],
            "coords": {"lat": lat, "lng": lng},
            "used_device_gps": use_gps,
        }

    if use_gps:
        return {
            "resolved": True,
            "raw_text": text or "Current GPS Location",
            "resolved_name": text or "GPS Pinned Location",
            "village_or_town": None,
            "mandal": None,
            "district": None,
            "state": "Andhra Pradesh",
            "coords": {"lat": float(device_gps["lat"]), "lng": float(device_gps["lng"])},
            "used_device_gps": True,
        }

    return {
        "resolved": False,
        "raw_text": text,
        "error": f"Could not resolve location '{text}' without coordinates",
    }


def check_road_accessibility(coords: dict[str, float]) -> dict[str, Any]:
    """Tool 4: Return max_vehicle_access and is_remote_off_road for given coordinates."""
    lat = float(coords["lat"])
    lng = float(coords["lng"])

    # Pedakakani inner workshop cluster (~16.3422, 80.4914) is off-road narrow lane
    dist_pedakakani_inner = haversine_km(lat, lng, 16.3422, 80.4914)
    # NH-16 highway corridor is near 16.3480, 80.4990
    dist_nh16 = haversine_km(lat, lng, 16.3480, 80.4990)

    if dist_pedakakani_inner <= 0.6 and dist_nh16 > 0.3:
        return {
            "coords": {"lat": lat, "lng": lng},
            "max_vehicle_access": "two_wheeler",
            "is_remote_off_road": True,
            "reason": "Narrow rural village lane; trucks and autos cannot enter directly.",
        }

    # Check if close to known highway/urban centers
    for loc in LOCATION_GAZETTEER.values():
        if not loc["is_remote_off_road"] and haversine_km(lat, lng, loc["lat"], loc["lng"]) <= 3.0:
            return {
                "coords": {"lat": lat, "lng": lng},
                "max_vehicle_access": loc["max_vehicle_access"],
                "is_remote_off_road": False,
                "reason": f"Accessible via {loc['village_or_town']} road network.",
            }

    # Default rural semi-accessible
    return {
        "coords": {"lat": lat, "lng": lng},
        "max_vehicle_access": "auto_or_mini_truck",
        "is_remote_off_road": True,
        "reason": "Semi-rural feeder road; large trucks require highway/hub handoff.",
    }


def find_first_mile_options(
    db: Session,
    coords: dict[str, float],
    weight_kg: float,
    deadline_iso: Optional[str] = None,
    radius_km: Optional[float] = None,
) -> dict[str, Any]:
    """Tool 5: Query POIs within 5 km and enforce strict India Post exclusion rules."""
    settings = get_settings()
    max_radius = radius_km if radius_km is not None else settings.first_mile_radius_km
    lat = float(coords["lat"])
    lng = float(coords["lng"])

    # Determine hours until deadline
    hours_until_deadline: Optional[float] = None
    if deadline_iso:
        try:
            dt = datetime.fromisoformat(deadline_iso.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            delta = dt - datetime.now(timezone.utc)
            hours_until_deadline = delta.total_seconds() / 3600.0
        except ValueError:
            hours_until_deadline = None

    india_post_excluded_reasons: list[str] = []
    if float(weight_kg) > 35.0:
        india_post_excluded_reasons.append(
            f"weight ({weight_kg} kg) exceeds 35 kg India Post limit"
        )
    if hours_until_deadline is not None and hours_until_deadline < 48.0:
        india_post_excluded_reasons.append(
            f"delivery deadline ({max(hours_until_deadline, 0):.1f}h) is under 48 hours"
        )

    pois = db.query(LandmarkPOI).all()
    options: list[dict[str, Any]] = []
    excluded_modes: list[dict[str, str]] = []

    if india_post_excluded_reasons:
        excluded_modes.append(
            ExcludedMode(
                mode="india_post",
                reason="India Post unavailable: " + " and ".join(india_post_excluded_reasons) + ".",
            ).model_dump()
        )

    for poi in pois:
        dist = haversine_km(lat, lng, poi.lat, poi.lng)
        if dist > max_radius:
            continue
        if poi.mode == "india_post" and india_post_excluded_reasons:
            continue

        opt = FirstMileOption(
            option_id=poi.option_id,
            name=poi.name,
            mode=poi.mode,  # type: ignore[arg-type]
            distance_km=dist,
            max_vehicle_access=poi.max_vehicle_access,  # type: ignore[arg-type]
            mandal=poi.mandal,
            district=poi.district,
            coords=Coordinates(lat=poi.lat, lng=poi.lng),
            handoff_type=poi.handoff_type,
            lead_time_minutes=poi.lead_time_minutes,
            contact_phone=poi.contact_phone,
        )
        options.append(opt.model_dump())

    options.sort(key=lambda o: o["distance_km"])
    return {
        "options": options,
        "excluded_modes": excluded_modes,
        "radius_km": max_radius,
    }


def ask_user(
    question: str,
    estimated_fields: dict[str, Any],
    first_mile_options: list[dict[str, Any]],
    allow_custom_landmark: bool = True,
    excluded_modes: Optional[list[dict[str, str]]] = None,
) -> dict[str, Any]:
    """Tool 6: Build structured clarification payload to pause agent and return to mobile app."""
    return {
        "action": "ask_user",
        "question": question,
        "estimated_fields": estimated_fields,
        "first_mile_options": first_mile_options,
        "excluded_modes": excluded_modes or [],
        "allow_custom_landmark": allow_custom_landmark,
    }


def submit_validated_shipment(
    db: Session,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Tool 7: Strict Pydantic v2 exit gate. Persists shipment and queues shipment.validated event."""
    validated = ValidatedShipmentPayload.model_validate(payload)
    date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
    suffix = f"{random.randint(1000, 9999)}"
    shipment_id = f"SHP_{date_part}_{suffix}"
    while db.get(ShipmentRecord, shipment_id) is not None:
        suffix = f"{random.randint(1000, 9999)}"
        shipment_id = f"SHP_{date_part}_{suffix}"

    validated.shipment_id = shipment_id
    record_dict = validated.model_dump(mode="json")

    shipment_row = ShipmentRecord(
        shipment_id=shipment_id,
        session_id=validated.session_id,
        business_id=validated.business_id,
        status="validated",
        payload=record_dict,
    )
    event_row = EventOutbox(
        event_type="shipment.validated",
        aggregate_id=shipment_id,
        payload={
            "event_type": "shipment.validated",
            "shipment_id": shipment_id,
            "business_id": validated.business_id,
            "session_id": validated.session_id,
            "shipment": record_dict,
        },
        status="queued",
    )

    db.add(shipment_row)
    db.add(event_row)
    db.commit()

    logger.info("Emitted shipment.validated event for %s", shipment_id)
    return {
        "submitted": True,
        "shipment_id": shipment_id,
        "shipment": record_dict,
        "event_emitted": "shipment.validated",
    }
