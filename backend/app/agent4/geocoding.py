"""Node 1 Engine: OSM + PostGIS Location Processing & Disambiguation."""

from __future__ import annotations

import logging
from typing import Any, Optional

import httpx

from app.agent4.config import Agent4Settings, get_agent4_settings
from app.agent4.schemas import DisambiguationCandidate, DisambiguationRequestItem, LocationInput

logger = logging.getLogger("agent4.geocoding")


# Curated Indian rural & semi-urban OSM/PostGIS gazetteer (Andhra Pradesh & Telangana)
# Includes intentional duplicate village names across districts to enforce disambiguation.
INDIAN_GAZETTEER: list[dict[str, Any]] = [
    {
        "place_id": "OSM_VJA_01",
        "names": ["vijayawada", "vijayawada autonagar", "autonagar vijayawada", "bezawada"],
        "village_or_panchayat": "Vijayawada",
        "mandal_or_taluk": "Vijayawada Urban",
        "district": "NTR",
        "state": "Andhra Pradesh",
        "pin_code": "520007",
        "lat": 16.5062,
        "lng": 80.6480,
        "road_class": "nh",
        "is_hub": True,
    },
    {
        "place_id": "OSM_GNT_01",
        "names": ["guntur", "guntur mirchi yard", "guntur market"],
        "village_or_panchayat": "Guntur",
        "mandal_or_taluk": "Guntur East",
        "district": "Guntur",
        "state": "Andhra Pradesh",
        "pin_code": "522001",
        "lat": 16.3067,
        "lng": 80.4365,
        "road_class": "nh",
        "is_hub": True,
    },
    {
        "place_id": "OSM_TNL_01",
        "names": ["tenali", "tenali mandi", "tenali market"],
        "village_or_panchayat": "Tenali",
        "mandal_or_taluk": "Tenali",
        "district": "Guntur",
        "state": "Andhra Pradesh",
        "pin_code": "522201",
        "lat": 16.2428,
        "lng": 80.6400,
        "road_class": "sh",
        "is_hub": True,
    },
    {
        "place_id": "OSM_PDK_01",
        "names": ["pedakakani", "pedakakani village"],
        "village_or_panchayat": "Pedakakani",
        "mandal_or_taluk": "Pedakakani",
        "district": "Guntur",
        "state": "Andhra Pradesh",
        "pin_code": "522509",
        "lat": 16.3400,
        "lng": 80.4900,
        "road_class": "village_unpaved",
        "is_hub": False,
    },
    {
        "place_id": "OSM_MGL_01",
        "names": ["mangalagiri", "mangalagiri handloom"],
        "village_or_panchayat": "Mangalagiri",
        "mandal_or_taluk": "Mangalagiri",
        "district": "Guntur",
        "state": "Andhra Pradesh",
        "pin_code": "522503",
        "lat": 16.4307,
        "lng": 80.5525,
        "road_class": "sh",
        "is_hub": False,
    },
    # Duplicate village name #1: Gollapudi (NTR vs Kurnool)
    {
        "place_id": "OSM_GLP_NTR",
        "names": ["gollapudi", "gollapudi market"],
        "village_or_panchayat": "Gollapudi",
        "mandal_or_taluk": "Vijayawada Rural",
        "district": "NTR",
        "state": "Andhra Pradesh",
        "pin_code": "521225",
        "lat": 16.5390,
        "lng": 80.5850,
        "road_class": "rural_paved",
        "is_hub": False,
    },
    {
        "place_id": "OSM_GLP_KNL",
        "names": ["gollapudi"],
        "village_or_panchayat": "Gollapudi",
        "mandal_or_taluk": "Nandikotkur",
        "district": "Nandyal",
        "state": "Andhra Pradesh",
        "pin_code": "518401",
        "lat": 15.8610,
        "lng": 78.2650,
        "road_class": "village_unpaved",
        "is_hub": False,
    },
    # Duplicate village name #2: Nandigama (NTR vs Ranga Reddy)
    {
        "place_id": "OSM_NDG_NTR",
        "names": ["nandigama"],
        "village_or_panchayat": "Nandigama",
        "mandal_or_taluk": "Nandigama",
        "district": "NTR",
        "state": "Andhra Pradesh",
        "pin_code": "521185",
        "lat": 16.7710,
        "lng": 80.2860,
        "road_class": "nh",
        "is_hub": False,
    },
    {
        "place_id": "OSM_NDG_RR",
        "names": ["nandigama"],
        "village_or_panchayat": "Nandigama",
        "mandal_or_taluk": "Nandigama",
        "district": "Ranga Reddy",
        "state": "Telangana",
        "pin_code": "509228",
        "lat": 17.1630,
        "lng": 78.1880,
        "road_class": "rural_paved",
        "is_hub": False,
    },
    {
        "place_id": "OSM_HYD_01",
        "names": ["hyderabad", "shamshabad", "hyderabad logistics park"],
        "village_or_panchayat": "Hyderabad",
        "mandal_or_taluk": "Shamshabad",
        "district": "Ranga Reddy",
        "state": "Telangana",
        "pin_code": "501218",
        "lat": 17.2403,
        "lng": 78.4294,
        "road_class": "nh",
        "is_hub": True,
    },
]

LOCAL_LANGUAGE_ALIASES: dict[str, str] = {
    "మిర్చి యార్డ్": "guntur mirchi yard",
    "ఆటోనగర్": "vijayawada autonagar",
    "తెనాలి మండి": "tenali mandi",
    "పెదకాకాని": "pedakakani",
    "గొల్లపూడి": "gollapudi",
    "గ్రామ పంచాయతీ": "",
}


def _normalize_query(loc: LocationInput) -> str:
    raw = " ".join(
        part
        for part in [
            loc.village_or_panchayat,
            loc.location_name,
            loc.landmark,
            loc.local_language_description,
        ]
        if part
    ).strip().lower()
    for alias, replacement in LOCAL_LANGUAGE_ALIASES.items():
        if alias in raw:
            raw = raw.replace(alias, replacement)
    return " ".join(raw.split())


async def _query_nominatim(query: str, settings: Agent4Settings) -> list[dict[str, Any]]:
    if not settings.allow_live_nominatim_http or not query:
        return []
    try:
        async with httpx.AsyncClient(timeout=settings.routing_timeout_seconds) as client:
            resp = await client.get(
                f"{settings.nominatim_base_url}/search",
                params={"q": f"{query}, India", "format": "json", "addressdetails": 1, "limit": 5},
                headers={"User-Agent": "smt_log-agent4/1.0"},
            )
            resp.raise_for_status()
            rows = resp.json()
            results = []
            for idx, r in enumerate(rows):
                addr = r.get("address", {})
                results.append(
                    {
                        "place_id": f"NOM_{r.get('place_id', idx)}",
                        "village_or_panchayat": addr.get("village") or addr.get("town") or addr.get("city") or query,
                        "mandal_or_taluk": addr.get("county") or addr.get("suburb") or "",
                        "district": addr.get("state_district") or addr.get("county") or "",
                        "state": addr.get("state") or "",
                        "pin_code": addr.get("postcode"),
                        "lat": float(r["lat"]),
                        "lng": float(r["lon"]),
                        "road_class": "unknown",
                    }
                )
            return results
    except Exception as exc:
        logger.warning("Nominatim lookup failed, using local PostGIS gazetteer: %s", exc)
        return []


def _match_gazetteer(loc: LocationInput) -> list[dict[str, Any]]:
    query = _normalize_query(loc)
    matches: list[dict[str, Any]] = []

    for entry in INDIAN_GAZETTEER:
        name_hit = any(n in query or query in n for n in entry["names"]) if query else False
        pin_hit = bool(loc.pin_code and entry.get("pin_code") == loc.pin_code)
        if not name_hit and not pin_hit:
            continue

        # Filter by district/mandal/state if user/Agent 2 provided them
        if loc.district and entry["district"].lower() != loc.district.strip().lower():
            continue
        if loc.mandal_or_taluk and entry["mandal_or_taluk"].lower() != loc.mandal_or_taluk.strip().lower():
            continue
        if loc.state and query and entry["state"].lower() != loc.state.strip().lower():
            # Only enforce state filter if user explicitly specified a non-default or matching state
            if loc.district or loc.pin_code:
                continue

        matches.append(entry)

    return matches


async def resolve_location_input(
    loc: LocationInput,
    settings: Optional[Agent4Settings] = None,
) -> tuple[Optional[dict[str, Any]], Optional[DisambiguationRequestItem]]:
    """Resolve a LocationInput to coordinates or return a strict disambiguation request."""
    cfg = settings or get_agent4_settings()

    # 1. Explicit GPS pin already provided
    if loc.lat is not None and loc.lng is not None:
        return (
            {
                "location_id": loc.location_id,
                "location_name": loc.location_name or loc.village_or_panchayat or f"{loc.lat},{loc.lng}",
                "village_or_panchayat": loc.village_or_panchayat,
                "mandal_or_taluk": loc.mandal_or_taluk,
                "district": loc.district,
                "state": loc.state,
                "pin_code": loc.pin_code,
                "lat": float(loc.lat),
                "lng": float(loc.lng),
                "road_class": loc.road_class,
                "operating_hours_start": loc.operating_hours_start,
                "operating_hours_end": loc.operating_hours_end,
                "resolution_source": "gps_pin",
            },
            None,
        )

    # 2. Local PostGIS / OSM gazetteer lookup
    matches = _match_gazetteer(loc)

    # 3. Optional live Nominatim fallback if gazetteer has no match
    if not matches:
        query_str = _normalize_query(loc)
        nom_matches = await _query_nominatim(query_str, cfg)
        matches = nom_matches

    if len(matches) == 1:
        m = matches[0]
        resolved_road_class = loc.road_class if loc.road_class != "unknown" else m.get("road_class", "unknown")
        return (
            {
                "location_id": loc.location_id,
                "location_name": loc.location_name or m["village_or_panchayat"],
                "village_or_panchayat": m["village_or_panchayat"],
                "mandal_or_taluk": m["mandal_or_taluk"],
                "district": m["district"],
                "state": m["state"],
                "pin_code": loc.pin_code or m.get("pin_code"),
                "lat": float(m["lat"]),
                "lng": float(m["lng"]),
                "road_class": resolved_road_class,
                "operating_hours_start": loc.operating_hours_start,
                "operating_hours_end": loc.operating_hours_end,
                "resolution_source": "osm_postgis_gazetteer",
            },
            None,
        )

    if len(matches) > 1:
        candidates = [
            DisambiguationCandidate(
                place_id=m["place_id"],
                display_name=f"{m['village_or_panchayat']}, {m['mandal_or_taluk']}, {m['district']}, {m['state']} ({m.get('pin_code', '')})",
                village_or_panchayat=m["village_or_panchayat"],
                mandal_or_taluk=m["mandal_or_taluk"],
                district=m["district"],
                state=m["state"],
                pin_code=m.get("pin_code"),
                lat=float(m["lat"]),
                lng=float(m["lng"]),
                confidence=round(1.0 / len(matches), 2),
            )
            for m in matches
        ]
        return (
            None,
            DisambiguationRequestItem(
                location_id=loc.location_id,
                query_text=loc.village_or_panchayat or loc.location_name or loc.local_language_description,
                reason="ambiguous_multiple_matches",
                candidates=candidates,
                action_required="Multiple villages matched. Select the exact district/mandal candidate or provide a GPS pin.",
            ),
        )

    return (
        None,
        DisambiguationRequestItem(
            location_id=loc.location_id,
            query_text=loc.village_or_panchayat or loc.location_name or loc.local_language_description,
            reason="missing_from_map",
            candidates=[],
            action_required="Location not found in OSM/PostGIS gazetteer. Please drop a GPS pin (lat/lng).",
        ),
    )


def get_nearest_transfer_hub(lat: float, lng: float) -> dict[str, Any]:
    """Return the nearest regional/collection hub from the PostGIS gazetteer."""
    from app.database import haversine_km

    hubs = [g for g in INDIAN_GAZETTEER if g.get("is_hub")]
    best = min(hubs, key=lambda h: haversine_km(lat, lng, h["lat"], h["lng"]))
    dist = haversine_km(lat, lng, best["lat"], best["lng"])
    return {**best, "distance_km": round(dist, 2)}
