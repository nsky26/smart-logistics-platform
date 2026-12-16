"""Node 5 Engine: Deterministic Operational Time, Fuel & Toll Estimator."""

from __future__ import annotations

from typing import Any, Optional

from app.agent4.config import Agent4Settings, get_agent4_settings
from app.agent4.schemas import FuelEstimate, TollAndFeeEstimate, VehicleProfile


DEFAULT_MILEAGE_KM_PER_UNIT: dict[str, float] = {
    "auto_cargo": 22.0,
    "tata_ace": 16.0,
    "mini_truck": 13.0,
    "pickup_lcv": 12.0,
    "eicher_14ft": 7.5,
    "hgv_truck": 4.5,
}

ROAD_CLASS_MILEAGE_FACTOR: dict[str, float] = {
    "nh": 1.05,
    "sh": 1.0,
    "district": 0.92,
    "rural_paved": 0.85,
    "village_unpaved": 0.72,
    "unknown": 0.88,
}

TOLL_RATE_PER_NH_KM_INR: dict[str, float] = {
    "auto_cargo": 0.0,
    "tata_ace": 1.15,
    "mini_truck": 1.45,
    "pickup_lcv": 1.65,
    "eicher_14ft": 2.40,
    "hgv_truck": 3.60,
}


def estimate_fuel(
    total_distance_km: float,
    stops: list[dict[str, Any]],
    vehicle: VehicleProfile,
    avg_load_kg: float,
    settings: Optional[Agent4Settings] = None,
) -> FuelEstimate:
    """Deterministically estimate fuel consumption (always labeled 'estimated', never 'measured')."""
    cfg = settings or get_agent4_settings()
    if vehicle.fuel_type == "unknown":
        return FuelEstimate(
            measurement_status="estimated",
            fuel_type="unknown",
            estimated_liters_or_kg=None,
            estimated_fuel_cost_inr=None,
            calculation_basis="Fuel type unknown; cannot compute exact liters/cost.",
        )

    base_mileage = vehicle.mileage_km_per_unit or DEFAULT_MILEAGE_KM_PER_UNIT.get(vehicle.vehicle_type, 10.0)
    road_classes = [s["location"].get("road_class", "unknown") for s in stops]
    avg_rc_factor = (
        sum(ROAD_CLASS_MILEAGE_FACTOR.get(rc, 0.88) for rc in road_classes) / len(road_classes)
        if road_classes
        else 0.9
    )
    load_ratio = min(1.0, max(0.0, avg_load_kg / max(vehicle.max_weight_kg, 1.0)))
    load_penalty = 1.0 - (0.12 * load_ratio)
    effective_mileage = max(2.5, base_mileage * avg_rc_factor * load_penalty)

    liters = round(total_distance_km / effective_mileage, 2)
    if vehicle.fuel_type == "cng":
        unit_price = cfg.cng_price_inr_per_kg
    elif vehicle.fuel_type == "petrol":
        unit_price = cfg.petrol_price_inr_per_liter
    elif vehicle.fuel_type == "electric":
        unit_price = 10.0
    else:
        unit_price = cfg.diesel_price_inr_per_liter

    cost_inr = round(liters * unit_price, 2)
    return FuelEstimate(
        measurement_status="estimated",
        fuel_type=vehicle.fuel_type,
        estimated_liters_or_kg=liters,
        estimated_fuel_cost_inr=cost_inr,
        calculation_basis=(
            f"Estimated using {vehicle.vehicle_type} base mileage {base_mileage} km/unit, "
            f"road factor {avg_rc_factor:.2f}, load factor {load_penalty:.2f}."
        ),
    )


def estimate_tolls_and_fees(
    stops: list[dict[str, Any]],
    vehicle: VehicleProfile,
    strategy: str,
) -> TollAndFeeEstimate:
    """Deterministically estimate NH tolls & mandi/parking fees without fabricating unknown toll data."""
    nh_km = 0.0
    unknown_segments = 0
    for s in stops[1:]:
        rc = s["location"].get("road_class", "unknown")
        dist = float(s.get("distance_from_prev_km", 0.0))
        if rc == "nh":
            nh_km += dist
        elif rc == "unknown":
            unknown_segments += 1

    # If road classes are unknown and no NH segments detected, never fabricate toll amounts
    if unknown_segments > 0 and nh_km == 0.0:
        return TollAndFeeEstimate(
            measurement_status="unknown",
            toll_inclusion_status=vehicle.toll_inclusion_status,
            estimated_toll_inr=None,
            estimated_parking_entry_inr=0.0,
            toll_plazas_count=0,
            note="Toll amount unknown because segment road classes/toll plaza data are unverified.",
        )

    if strategy == "lowest_cost" and nh_km < 30.0:
        # Toll-free SH/district bypasses
        nh_km = 0.0

    rate = TOLL_RATE_PER_NH_KM_INR.get(vehicle.vehicle_type, 1.5)
    est_toll = round(nh_km * rate, 2) if nh_km >= 15.0 else 0.0
    plazas = int(nh_km // 45) + (1 if nh_km >= 15.0 else 0)
    parking = 50.0 * sum(1 for s in stops if s["stop_type"] in ("pickup", "delivery"))

    return TollAndFeeEstimate(
        measurement_status="estimated",
        toll_inclusion_status=vehicle.toll_inclusion_status,
        estimated_toll_inr=est_toll,
        estimated_parking_entry_inr=round(parking, 2),
        toll_plazas_count=plazas,
        note=f"Toll status relative to Agent 3 quote: {vehicle.toll_inclusion_status}.",
    )
