"""Node 4 Engine: Multi-Stop VRP / CVRP / VRPTW Optimization (Google OR-Tools)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from app.agent4.config import Agent4Settings, get_agent4_settings
from app.agent4.geocoding import get_nearest_transfer_hub
from app.agent4.schemas import (
    InfeasibilityAlternative,
    InfeasibilityReport,
    ShipmentStopSpec,
    VehicleProfile,
)


def _parse_iso(iso_str: str) -> datetime:
    dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _minutes_from_base(dt: datetime, base: datetime) -> int:
    return max(0, int(round((dt - base).total_seconds() / 60.0)))


def solve_vrptw(
    shipments: list[ShipmentStopSpec],
    vehicle: VehicleProfile,
    departure_time_iso: str,
    node_locations: list[dict[str, Any]],
    node_id_to_index: dict[str, int],
    distance_matrix_km: list[list[float]],
    duration_matrix_min: list[list[float]],
    blocked_location_ids: list[str],
    recommended_hub: Optional[dict[str, Any]] = None,
    strategy: str = "best_road_accessibility",
    evaluate_return_route: bool = False,
    traffic_multiplier: float = 1.0,
    settings: Optional[Agent4Settings] = None,
) -> tuple[Optional[dict[str, Any]], Optional[InfeasibilityReport]]:
    """Solve multi-stop CVRP + VRPTW with Pickup & Delivery using Google OR-Tools."""
    cfg = settings or get_agent4_settings()
    base_dt = _parse_iso(departure_time_iso)

    # 1. Pre-check hard blockers (blocked roads, single-shipment overcapacity)
    if blocked_location_ids:
        hub_name = recommended_hub["village_or_panchayat"] if recommended_hub else "nearest district hub"
        return None, InfeasibilityReport(
            is_infeasible=True,
            exact_reason=(
                f"Vehicle {vehicle.vehicle_type} ({vehicle.vehicle_id}) cannot access restricted/blocked location(s): "
                f"{', '.join(blocked_location_ids)}."
            ),
            conflicting_shipment_ids=[
                s.shipment_id
                for s in shipments
                if s.pickup_location.location_id in blocked_location_ids
                or s.delivery_location.location_id in blocked_location_ids
            ],
            alternatives=[
                InfeasibilityAlternative(
                    option_type="smaller_feeder_vehicle",
                    description=f"Use a smaller feeder vehicle (e.g. Tata Ace) for restricted village road access.",
                    suggested_vehicle_type="tata_ace",
                ),
                InfeasibilityAlternative(
                    option_type="transfer_hub_split",
                    description=f"Transfer cargo at {hub_name} between feeder vehicle and linehaul truck.",
                    suggested_hub_name=hub_name,
                ),
            ],
        )

    for s in shipments:
        if s.weight_kg > vehicle.max_weight_kg or s.volume_cft > vehicle.max_volume_cft:
            return None, InfeasibilityReport(
                is_infeasible=True,
                exact_reason=(
                    f"Shipment {s.shipment_id} ({s.weight_kg} kg, {s.volume_cft} cft) exceeds vehicle "
                    f"{vehicle.vehicle_type} capacity ({vehicle.max_weight_kg} kg, {vehicle.max_volume_cft} cft)."
                ),
                conflicting_shipment_ids=[s.shipment_id],
                alternatives=[
                    InfeasibilityAlternative(
                        option_type="larger_vehicle",
                        description="Assign a higher-capacity vehicle (e.g. Eicher 14ft or HGV).",
                        suggested_vehicle_type="eicher_14ft",
                    ),
                    InfeasibilityAlternative(
                        option_type="multi_leg_split",
                        description="Split shipment across multiple trips or vehicles.",
                    ),
                ],
            )

    # 2. Build OR-Tools node list:
    #    0 = depot_start
    #    1..2*K = pickup_k, delivery_k for each shipment k
    stops_meta: list[dict[str, Any]] = [
        {
            "stop_type": "depot_start",
            "shipment_id": None,
            "location": node_locations[node_id_to_index[vehicle.depot_location.location_id]],
            "matrix_idx": node_id_to_index[vehicle.depot_location.location_id],
            "weight_delta": 0,
            "volume_delta": 0,
            "op_minutes": 0,
            "tw_start": 0,
            "tw_end": 10080,  # 7 days horizon
            "earliest_iso": departure_time_iso,
            "latest_iso": None,
        }
    ]

    pd_pairs: list[tuple[int, int]] = []
    for s in shipments:
        p_loc_id = s.pickup_location.location_id
        d_loc_id = s.delivery_location.location_id
        p_mat_idx = node_id_to_index[p_loc_id]
        d_mat_idx = node_id_to_index[d_loc_id]

        e_dt = _parse_iso(s.earliest_pickup_iso)
        l_dt = _parse_iso(s.latest_delivery_iso)
        e_min = _minutes_from_base(e_dt, base_dt)
        l_min = max(0, int(round((l_dt - base_dt).total_seconds() / 60.0)))

        if l_min <= 0 or l_min < e_min:
            suggested_dl = (base_dt + timedelta(hours=6)).isoformat()
            return None, InfeasibilityReport(
                is_infeasible=True,
                exact_reason=f"Deadline for shipment {s.shipment_id} ({s.latest_delivery_iso}) is already expired or before earliest pickup.",
                conflicting_shipment_ids=[s.shipment_id],
                alternatives=[
                    InfeasibilityAlternative(
                        option_type="revised_deadline",
                        description=f"Extend delivery deadline for {s.shipment_id} to at least {suggested_dl}.",
                        suggested_deadline_iso=suggested_dl,
                    )
                ],
            )

        load_min = s.loading_minutes if s.loading_minutes is not None else cfg.default_loading_minutes_per_stop
        unload_min = s.unloading_minutes if s.unloading_minutes is not None else cfg.default_unloading_minutes_per_stop

        p_idx = len(stops_meta)
        stops_meta.append(
            {
                "stop_type": "pickup",
                "shipment_id": s.shipment_id,
                "location": node_locations[p_mat_idx],
                "matrix_idx": p_mat_idx,
                "weight_delta": int(round(s.weight_kg)),
                "volume_delta": int(round(s.volume_cft)),
                "op_minutes": int(load_min),
                "tw_start": e_min,
                "tw_end": max(e_min, l_min - int(unload_min)),
                "earliest_iso": s.earliest_pickup_iso,
                "latest_iso": s.latest_delivery_iso,
            }
        )

        d_idx = len(stops_meta)
        stops_meta.append(
            {
                "stop_type": "delivery",
                "shipment_id": s.shipment_id,
                "location": node_locations[d_mat_idx],
                "matrix_idx": d_mat_idx,
                "weight_delta": -int(round(s.weight_kg)),
                "volume_delta": -int(round(s.volume_cft)),
                "op_minutes": int(unload_min),
                "tw_start": e_min,
                "tw_end": l_min,
                "earliest_iso": s.earliest_pickup_iso,
                "latest_iso": s.latest_delivery_iso,
            }
        )
        pd_pairs.append((p_idx, d_idx))

    n_nodes = len(stops_meta)
    manager = pywrapcp.RoutingIndexManager(n_nodes, 1, 0)
    routing = pywrapcp.RoutingModel(manager)

    # Cost callback based on strategy
    def cost_callback(from_index: int, to_index: int) -> int:
        f_node = manager.IndexToNode(from_index)
        t_node = manager.IndexToNode(to_index)
        if not evaluate_return_route and t_node == 0:
            return 0
        f_mat = stops_meta[f_node]["matrix_idx"]
        t_mat = stops_meta[t_node]["matrix_idx"]
        dist = distance_matrix_km[f_mat][t_mat]
        dur = duration_matrix_min[f_mat][t_mat] * traffic_multiplier
        if strategy == "shortest_distance":
            return int(round(dist * 100))
        if strategy == "fastest_time":
            return int(round(dur * 100))
        if strategy == "lowest_cost":
            return int(round(dist * 100 + dur * 10))
        # best_road_accessibility
        rc = stops_meta[t_node]["location"].get("road_class", "unknown")
        penalty = 250 if rc == "village_unpaved" else (80 if rc == "unknown" else 0)
        return int(round(dist * 80 + dur * 40 + penalty))

    transit_cb_idx = routing.RegisterTransitCallback(cost_callback)
    routing.SetArcCostEvaluatorOfAllVehicles(transit_cb_idx)

    # Time Dimension (driving + operational service time)
    def time_callback(from_index: int, to_index: int) -> int:
        f_node = manager.IndexToNode(from_index)
        t_node = manager.IndexToNode(to_index)
        if not evaluate_return_route and t_node == 0:
            return 0
        f_mat = stops_meta[f_node]["matrix_idx"]
        t_mat = stops_meta[t_node]["matrix_idx"]
        drive = int(round(duration_matrix_min[f_mat][t_mat] * traffic_multiplier))
        service = stops_meta[f_node]["op_minutes"]
        return drive + service

    time_cb_idx = routing.RegisterTransitCallback(time_callback)
    routing.AddDimension(time_cb_idx, 1440, 10080, False, "Time")
    time_dim = routing.GetDimensionOrDie("Time")

    for node_idx, meta in enumerate(stops_meta):
        index = manager.NodeToIndex(node_idx)
        time_dim.CumulVar(index).SetRange(meta["tw_start"], meta["tw_end"])

    # Weight Capacity Dimension (supports intermediate unloading via negative deltas)
    def weight_callback(from_index: int) -> int:
        return stops_meta[manager.IndexToNode(from_index)]["weight_delta"]

    weight_cb_idx = routing.RegisterUnaryTransitCallback(weight_callback)
    routing.AddDimensionWithVehicleCapacity(
        weight_cb_idx, 0, [int(round(vehicle.max_weight_kg))], True, "Weight"
    )

    # Volume Capacity Dimension
    def volume_callback(from_index: int) -> int:
        return stops_meta[manager.IndexToNode(from_index)]["volume_delta"]

    volume_cb_idx = routing.RegisterUnaryTransitCallback(volume_callback)
    routing.AddDimensionWithVehicleCapacity(
        volume_cb_idx, 0, [int(round(vehicle.max_volume_cft))], True, "Volume"
    )

    # Pickup & Delivery precedence
    for p_idx, d_idx in pd_pairs:
        p_index = manager.NodeToIndex(p_idx)
        d_index = manager.NodeToIndex(d_idx)
        routing.AddPickupAndDelivery(p_index, d_index)
        routing.solver().Add(routing.VehicleVar(p_index) == routing.VehicleVar(d_index))
        routing.solver().Add(time_dim.CumulVar(p_index) <= time_dim.CumulVar(d_index))

    search_params = pywrapcp.DefaultRoutingSearchParameters()
    search_params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
    search_params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    search_params.time_limit.seconds = cfg.vrp_time_limit_seconds

    solution = routing.SolveWithParameters(search_params)
    if solution is None:
        # Compute minimum required travel time for clear infeasibility explanation
        return None, InfeasibilityReport(
            is_infeasible=True,
            exact_reason=(
                "No feasible VRPTW sequence satisfies all pickup/delivery deadlines and vehicle capacity constraints."
            ),
            conflicting_shipment_ids=[s.shipment_id for s in shipments],
            alternatives=[
                InfeasibilityAlternative(
                    option_type="revised_deadline",
                    description="Extend the tightest delivery deadline or shift departure time earlier.",
                    suggested_deadline_iso=(base_dt + timedelta(hours=8)).isoformat(),
                ),
                InfeasibilityAlternative(
                    option_type="multi_leg_split",
                    description="Split conflicting stops across two separate vehicles or a hub transfer.",
                    suggested_hub_name=get_nearest_transfer_hub(
                        node_locations[0]["lat"], node_locations[0]["lng"]
                    )["village_or_panchayat"],
                ),
            ],
        )

    # Extract ordered stop sequence
    ordered_stops: list[dict[str, Any]] = []
    index = routing.Start(0)
    prev_mat_idx = stops_meta[0]["matrix_idx"]
    current_weight = 0.0
    current_volume = 0.0
    seq = 0
    total_dist_km = 0.0
    total_drive_min = 0.0
    total_op_min = 0.0

    while not routing.IsEnd(index):
        node_idx = manager.IndexToNode(index)
        meta = stops_meta[node_idx]
        mat_idx = meta["matrix_idx"]
        arrival_min = solution.Value(time_dim.CumulVar(index))
        op_min = float(meta["op_minutes"])
        departure_min = arrival_min + op_min

        dist_from_prev = 0.0 if seq == 0 else distance_matrix_km[prev_mat_idx][mat_idx]
        drive_from_prev = 0.0 if seq == 0 else round(duration_matrix_min[prev_mat_idx][mat_idx] * traffic_multiplier, 1)

        total_dist_km += dist_from_prev
        total_drive_min += drive_from_prev
        total_op_min += op_min

        current_weight += float(meta["weight_delta"])
        current_volume += float(meta["volume_delta"])
        rem_w = round(max(0.0, vehicle.max_weight_kg - current_weight), 2)
        rem_v = round(max(0.0, vehicle.max_volume_cft - current_volume), 2)

        ordered_stops.append(
            {
                "stop_sequence": seq,
                "stop_type": meta["stop_type"],
                "shipment_id": meta["shipment_id"],
                "location": meta["location"],
                "earliest_window_iso": meta["earliest_iso"],
                "latest_window_iso": meta["latest_iso"],
                "estimated_arrival_iso": (base_dt + timedelta(minutes=arrival_min)).isoformat(),
                "estimated_departure_iso": (base_dt + timedelta(minutes=departure_min)).isoformat(),
                "driving_minutes_from_prev": drive_from_prev,
                "operational_minutes": op_min,
                "distance_from_prev_km": round(dist_from_prev, 2),
                "weight_delta_kg": float(meta["weight_delta"]),
                "volume_delta_cft": float(meta["volume_delta"]),
                "remaining_weight_cap_kg": rem_w,
                "remaining_volume_cap_cft": rem_v,
            }
        )
        prev_mat_idx = mat_idx
        seq += 1
        index = solution.Value(routing.NextVar(index))

    # Detour check for multi-shipment consolidation
    if len(shipments) > 1:
        direct_sum = sum(
            distance_matrix_km[node_id_to_index[s.pickup_location.location_id]][
                node_id_to_index[s.delivery_location.location_id]
            ]
            for s in shipments
        )
        if direct_sum > 0 and total_dist_km > direct_sum * cfg.max_detour_ratio:
            return None, InfeasibilityReport(
                is_infeasible=True,
                exact_reason=(
                    f"Multi-stop detour ({round(total_dist_km, 1)} km) exceeds max allowed detour ratio "
                    f"({cfg.max_detour_ratio}x over {round(direct_sum, 1)} km direct)."
                ),
                conflicting_shipment_ids=[s.shipment_id for s in shipments],
                alternatives=[
                    InfeasibilityAlternative(
                        option_type="drop_detour_shipment",
                        description="Split the outlying shipment onto a separate route to eliminate excessive detour.",
                    )
                ],
            )

    return {
        "strategy": strategy,
        "stops": ordered_stops,
        "total_distance_km": round(total_dist_km, 2),
        "estimated_driving_minutes": round(total_drive_min, 1),
        "estimated_operational_minutes": round(total_op_min, 1),
        "estimated_total_minutes": round(total_drive_min + total_op_min, 1),
    }, None
