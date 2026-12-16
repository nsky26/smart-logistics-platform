"""Hierarchical rural geo discovery, backhaul matching, and multi-leg planning."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.agent3.config import Agent3Settings
from app.agent3.schemas import DiscoveryRequest, GeoLevel, GeoPoint, RouteLeg
from app.database import haversine_km

# Known ambiguous rural village names in AP/Telangana requiring mandal/district disambiguation
AMBIGUOUS_VILLAGES: dict[str, list[str]] = {
    "ramapuram": ["Guntur / Pedakakani", "Kadapa / Rayachoti", "Nellore / Kavali"],
    "venkatapuram": ["Guntur / Mangalagiri", "Khammam / Burgampahad", "Chittoor / Tirupati"],
    "gopalapuram": ["East Godavari / Kovvur", "West Godavari / Devarapalli", "Visakhapatnam / Pendurthi"],
    "lakshmipuram": ["Krishna / Challapalli", "Guntur / Bapatla", "Prakasam / Ongole"],
}

# Regional town hubs for multi-leg feeder -> linehaul -> last-mile handovers
REGIONAL_TOWN_HUBS: list[dict[str, Any]] = [
    {
        "name": "Guntur Transport Nagar Hub",
        "village_or_town": "Guntur",
        "mandal": "Guntur",
        "district": "Guntur",
        "state": "Andhra Pradesh",
        "lat": 16.3067,
        "lng": 80.4365,
        "road_class": "town_hub_road",
    },
    {
        "name": "Vijayawada Autonagar Hub",
        "village_or_town": "Vijayawada",
        "mandal": "Vijayawada",
        "district": "NTR",
        "state": "Andhra Pradesh",
        "lat": 16.5062,
        "lng": 80.6480,
        "road_class": "town_hub_road",
    },
    {
        "name": "Hyderabad Nacharam Logistics Hub",
        "village_or_town": "Hyderabad",
        "mandal": "Uppal",
        "district": "Medchal-Malkajgiri",
        "state": "Telangana",
        "lat": 17.4326,
        "lng": 78.5540,
        "road_class": "town_hub_road",
    },
    {
        "name": "Tirupati Renigunta Hub",
        "village_or_town": "Renigunta",
        "mandal": "Renigunta",
        "district": "Tirupati",
        "state": "Andhra Pradesh",
        "lat": 13.6373,
        "lng": 79.5122,
        "road_class": "town_hub_road",
    },
]


def detect_ambiguous_locations(req: DiscoveryRequest) -> list[str]:
    """Flag ambiguous village names when mandal and district are missing."""
    issues: list[str] = []
    for label, pt in (("pickup", req.pickup), ("destination", req.destination)):
        v_key = pt.village_or_town.strip().lower()
        if v_key in AMBIGUOUS_VILLAGES and not (pt.mandal.strip() and pt.district.strip()):
            choices = ", ".join(AMBIGUOUS_VILLAGES[v_key])
            issues.append(
                f"Ambiguous {label} village '{pt.village_or_town}' (matches {choices}). "
                "Please specify mandal and district."
            )
    return issues


def nearest_town_hub(pt: GeoPoint) -> GeoPoint:
    best = min(REGIONAL_TOWN_HUBS, key=lambda h: haversine_km(pt.lat, pt.lng, h["lat"], h["lng"]))
    return GeoPoint(
        lat=best["lat"],
        lng=best["lng"],
        village_or_town=best["village_or_town"],
        mandal=best["mandal"],
        district=best["district"],
        state=best["state"],
        road_class="town_hub_road",
        road_serviceability_confirmed=True,
    )


def plan_route_legs(req: DiscoveryRequest) -> tuple[bool, list[RouteLeg]]:
    """Determine if direct transport works or if multi-leg village->hub->city is required."""
    direct_km = haversine_km(req.pickup.lat, req.pickup.lng, req.destination.lat, req.destination.lng)
    needs_feeder = req.pickup.road_class == "village_unpaved" and direct_km > 80.0
    needs_last_mile = req.destination.road_class == "village_unpaved" and direct_km > 80.0

    deadline_dt = datetime.fromisoformat(req.deadline_iso.replace("Z", "+00:00"))
    pickup_dt = (
        datetime.fromisoformat(req.preferred_pickup_iso.replace("Z", "+00:00"))
        if req.preferred_pickup_iso
        else deadline_dt - timedelta(hours=24)
    )

    if not req.allow_multi_leg or (not needs_feeder and not needs_last_mile):
        return False, [
            RouteLeg(
                leg_id="LEG_1",
                sequence=1,
                leg_type="direct",
                origin=req.pickup,
                destination=req.destination,
                distance_km=round(direct_km * 1.25, 2),
                earliest_handover_iso=pickup_dt.isoformat(),
                latest_handover_iso=deadline_dt.isoformat(),
            )
        ]

    legs: list[RouteLeg] = []
    seq = 1
    current_origin = req.pickup
    current_time = pickup_dt

    if needs_feeder:
        hub = nearest_town_hub(req.pickup)
        leg1_km = round(haversine_km(current_origin.lat, current_origin.lng, hub.lat, hub.lng) * 1.25, 2)
        handover_1 = current_time + timedelta(hours=max(2.0, leg1_km / 25.0))
        legs.append(
            RouteLeg(
                leg_id=f"LEG_{seq}",
                sequence=seq,
                leg_type="first_mile_feeder",
                origin=current_origin,
                destination=hub,
                distance_km=leg1_km,
                earliest_handover_iso=current_time.isoformat(),
                latest_handover_iso=handover_1.isoformat(),
            )
        )
        seq += 1
        current_origin = hub
        current_time = handover_1 + timedelta(hours=1)

    if needs_last_mile:
        dest_hub = nearest_town_hub(req.destination)
        linehaul_km = round(
            haversine_km(current_origin.lat, current_origin.lng, dest_hub.lat, dest_hub.lng) * 1.2, 2
        )
        handover_2 = deadline_dt - timedelta(hours=3)
        legs.append(
            RouteLeg(
                leg_id=f"LEG_{seq}",
                sequence=seq,
                leg_type="linehaul_ptl",
                origin=current_origin,
                destination=dest_hub,
                distance_km=linehaul_km,
                earliest_handover_iso=current_time.isoformat(),
                latest_handover_iso=handover_2.isoformat(),
            )
        )
        seq += 1
        last_km = round(
            haversine_km(dest_hub.lat, dest_hub.lng, req.destination.lat, req.destination.lng) * 1.25, 2
        )
        legs.append(
            RouteLeg(
                leg_id=f"LEG_{seq}",
                sequence=seq,
                leg_type="last_mile_delivery",
                origin=dest_hub,
                destination=req.destination,
                distance_km=last_km,
                earliest_handover_iso=(handover_2 + timedelta(minutes=45)).isoformat(),
                latest_handover_iso=deadline_dt.isoformat(),
            )
        )
    else:
        linehaul_km = round(
            haversine_km(current_origin.lat, current_origin.lng, req.destination.lat, req.destination.lng) * 1.2,
            2,
        )
        legs.append(
            RouteLeg(
                leg_id=f"LEG_{seq}",
                sequence=seq,
                leg_type="linehaul_ptl",
                origin=current_origin,
                destination=req.destination,
                distance_km=linehaul_km,
                earliest_handover_iso=current_time.isoformat(),
                latest_handover_iso=deadline_dt.isoformat(),
            )
        )

    return True, legs


def hierarchical_geo_filter(
    candidates: list[dict[str, Any]],
    leg: RouteLeg,
    settings: Agent3Settings,
    peak_season: bool = False,
) -> tuple[GeoLevel, list[dict[str, Any]], list[str]]:
    """Expand search hierarchy: village -> mandal -> town_hub -> district -> interstate.

    Also matches backhaul (return-load) vehicles along the leg corridor.
    """
    levels: list[tuple[GeoLevel, float]] = [
        ("village", settings.radius_village_km),
        ("mandal", settings.radius_mandal_km),
        ("town_hub", settings.radius_town_hub_km),
        ("district", settings.radius_district_km),
        ("interstate", settings.radius_interstate_km),
    ]
    adjustments: list[str] = []
    if peak_season:
        adjustments.append("Peak-season expansion: broadening search to nearby town hubs and backhaul vehicles.")

    origin = leg.origin
    dest = leg.destination
    corridor_tags = {
        origin.district.lower(),
        dest.district.lower(),
        origin.village_or_town.lower(),
        dest.village_or_town.lower(),
    } - {""}

    for level_name, radius_km in levels:
        matched: list[dict[str, Any]] = []
        for cand in candidates:
            dist_from_origin = haversine_km(
                origin.lat,
                origin.lng,
                float(cand.get("current_lat", cand["base_lat"])),
                float(cand.get("current_lng", cand["base_lng"])),
            )
            effective_radius = max(radius_km, float(cand.get("service_radius_km", 0.0)) if level_name != "village" else radius_km)
            in_radius = dist_from_origin <= effective_radius

            # Backhaul / return-load check
            is_backhaul_match = False
            if cand.get("is_backhaul_available") and cand.get("backhaul_corridor"):
                bh = str(cand["backhaul_corridor"]).lower()
                if any(tag in bh for tag in corridor_tags) and dist_from_origin <= (
                    radius_km + settings.backhaul_corridor_buffer_km
                ):
                    is_backhaul_match = True

            if in_radius or is_backhaul_match:
                enriched = dict(cand)
                enriched["leg_id"] = leg.leg_id
                enriched["distance_to_pickup_km"] = dist_from_origin
                enriched["matched_via_backhaul"] = is_backhaul_match
                enriched["geo_level_matched"] = level_name
                matched.append(enriched)

        if matched and not (peak_season and level_name == "village"):
            return level_name, matched, adjustments

    return "interstate", [], adjustments
