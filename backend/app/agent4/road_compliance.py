"""Node 3 Engine: Indian Road, Seasonal & Compliance Evaluator (Deterministic)."""

from __future__ import annotations

from typing import Any, Optional

from app.agent4.geocoding import get_nearest_transfer_hub
from app.agent4.schemas import RoadComplianceFinding, VehicleProfile


# Known rural/urban restrictions (mirrors road_restriction_cache seed)
KNOWN_RESTRICTIONS: dict[str, dict[str, Any]] = {
    "pedakakani": {
        "max_width_meters": 2.1,
        "max_weight_kg": 3500.0,
        "heavy_vehicle_restricted_hours": None,
        "seasonal_status": "monsoon_flood_risk",
        "is_passable": True,
        "requires_local_confirmation": True,
        "notes": "Narrow rural approach road (2.1m); unsafe for HGV/Eicher 14ft.",
    },
    "vijayawada": {
        "max_width_meters": 3.5,
        "max_weight_kg": 25000.0,
        "heavy_vehicle_restricted_hours": "08:00-21:00 (city core; Autonagar bypass open 24h)",
        "seasonal_status": "clear",
        "is_passable": True,
        "requires_local_confirmation": False,
        "notes": "Heavy vehicle no-entry in city core during day; use Autonagar bypass.",
    },
    "guntur": {
        "max_width_meters": 3.2,
        "max_weight_kg": 20000.0,
        "heavy_vehicle_restricted_hours": "09:00-20:00 (Mirchi Yard peak congestion)",
        "seasonal_status": "market_congestion",
        "is_passable": True,
        "requires_local_confirmation": False,
        "notes": "Mirchi Yard market congestion between 09:00 and 20:00.",
    },
}


class SeasonalAdvisoryAdapter:
    """Pluggable adapter for monsoon/flooding/landslide advisories."""

    def get_advisory(self, location: dict[str, Any], monsoon_season: bool, festival_day: bool) -> tuple[str, list[str]]:
        warnings: list[str] = []
        rc = location.get("road_class", "unknown")
        if monsoon_season and rc in ("village_unpaved", "rural_paved"):
            warnings.append(
                f"Monsoon advisory: {location.get('location_name')} ({rc}) has waterlogging/mud risk; requires local confirmation."
            )
            return "monsoon_flood_risk", warnings
        if festival_day:
            warnings.append(
                f"Festival/shandy market congestion expected near {location.get('location_name')}."
            )
            return "market_congestion", warnings
        return "clear", warnings


def evaluate_locations_compliance(
    locations: list[dict[str, Any]],
    vehicle: VehicleProfile,
    monsoon_season: bool = False,
    festival_day: bool = False,
    active_road_closures: Optional[list[str]] = None,
    advisory_adapter: Optional[SeasonalAdvisoryAdapter] = None,
) -> tuple[list[RoadComplianceFinding], list[str], Optional[dict[str, Any]]]:
    """Deterministically evaluate road classes, vehicle dimensions, seasonal & interstate rules."""
    adapter = advisory_adapter or SeasonalAdvisoryAdapter()
    closures = {c.lower() for c in (active_road_closures or [])}
    findings: list[RoadComplianceFinding] = []
    blocked_ids: list[str] = []
    recommended_hub: Optional[dict[str, Any]] = None

    vehicle_gross_kg = vehicle.gross_weight_kg or (vehicle.max_weight_kg * 1.8)
    states_seen = {loc.get("state", "").strip().lower() for loc in locations if loc.get("state")}
    is_interstate = len(states_seen) > 1

    for loc in locations:
        loc_id = loc["location_id"]
        loc_name = loc.get("location_name", loc_id)
        village_key = (loc.get("village_or_panchayat") or loc_name).strip().lower()
        rc = loc.get("road_class", "unknown")
        warnings: list[str] = []
        requires_conf = False
        is_accessible: Optional[bool] = True
        rec_action: Optional[str] = None
        hv_rule: Optional[str] = None

        # Explicit closure check
        if loc_id.lower() in closures or village_key in closures:
            is_accessible = False
            blocked_ids.append(loc_id)
            warnings.append(f"Road closure reported for {loc_name}.")
            rec_action = "use_transfer_hub"
            if recommended_hub is None:
                recommended_hub = get_nearest_transfer_hub(loc["lat"], loc["lng"])

        restriction = KNOWN_RESTRICTIONS.get(village_key)
        if restriction:
            if restriction.get("max_width_meters") and vehicle.width_meters > restriction["max_width_meters"]:
                is_accessible = False
                blocked_ids.append(loc_id)
                rec_action = "smaller_feeder_vehicle_or_transfer_hub"
                warnings.append(
                    f"Vehicle width {vehicle.width_meters}m exceeds {loc_name} road limit {restriction['max_width_meters']}m."
                )
                if recommended_hub is None:
                    recommended_hub = get_nearest_transfer_hub(loc["lat"], loc["lng"])

            if restriction.get("max_weight_kg") and vehicle_gross_kg > restriction["max_weight_kg"]:
                is_accessible = False
                blocked_ids.append(loc_id)
                rec_action = "smaller_feeder_vehicle_or_transfer_hub"
                warnings.append(
                    f"Vehicle gross weight {vehicle_gross_kg:.0f}kg exceeds bridge/road limit {restriction['max_weight_kg']:.0f}kg at {loc_name}."
                )
                if recommended_hub is None:
                    recommended_hub = get_nearest_transfer_hub(loc["lat"], loc["lng"])

            hv_rule = restriction.get("heavy_vehicle_restricted_hours")
            if hv_rule and vehicle.vehicle_type in ("eicher_14ft", "hgv_truck"):
                warnings.append(f"Heavy-vehicle timing rule at {loc_name}: {hv_rule}.")

            if restriction.get("requires_local_confirmation"):
                requires_conf = True

        # Unknown road class or unpaved road must never be guaranteed passable
        if rc in ("unknown", "village_unpaved"):
            requires_conf = True
            if rc == "unknown":
                is_accessible = None if is_accessible is True else is_accessible
                warnings.append(f"Road class unknown for {loc_name}; requires_local_confirmation=true.")
            elif vehicle.vehicle_type in ("eicher_14ft", "hgv_truck") and is_accessible is True:
                is_accessible = False
                blocked_ids.append(loc_id)
                rec_action = "smaller_feeder_vehicle_or_transfer_hub"
                warnings.append(
                    f"{vehicle.vehicle_type} cannot safely access village_unpaved road at {loc_name}; use Tata Ace/feeder or transfer hub."
                )
                if recommended_hub is None:
                    recommended_hub = get_nearest_transfer_hub(loc["lat"], loc["lng"])

        seasonal_status, seasonal_warnings = adapter.get_advisory(loc, monsoon_season, festival_day)
        warnings.extend(seasonal_warnings)
        if seasonal_status == "monsoon_flood_risk":
            requires_conf = True

        interstate_note: Optional[str] = None
        if is_interstate:
            if not vehicle.interstate_permitted:
                is_accessible = False
                blocked_ids.append(loc_id)
                rec_action = "use_transfer_hub"
                interstate_note = "Interstate route requires national/interstate permit; vehicle lacks permit."
                warnings.append(interstate_note)
            else:
                interstate_note = "Interstate checkpost & e-Way bill verification required at state border."
                warnings.append(interstate_note)

        findings.append(
            RoadComplianceFinding(
                location_id=loc_id,
                location_name=loc_name,
                road_class=rc,
                is_accessible=is_accessible,
                requires_local_confirmation=requires_conf,
                seasonal_status=seasonal_status,
                heavy_vehicle_restriction=hv_rule,
                interstate_border_note=interstate_note,
                recommended_action=rec_action,
                warnings=warnings,
            )
        )

    return findings, list(dict.fromkeys(blocked_ids)), recommended_hub
