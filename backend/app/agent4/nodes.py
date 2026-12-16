"""All 8 async LangGraph nodes for Agent 4: Route Optimisation Agent."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.agent4.config import Agent4Settings, get_agent4_settings
from app.agent4.estimator import estimate_fuel, estimate_tolls_and_fees
from app.agent4.geocoding import get_nearest_transfer_hub, resolve_location_input
from app.agent4.llm import generate_route_explanation
from app.agent4.models import (
    RouteHistoryRecord,
    RouteRecord,
    RouteRevisionRecord,
    RouteStopRecord,
)
from app.agent4.road_compliance import evaluate_locations_compliance
from app.agent4.routing_engine import RouteMatrixCache, compute_distance_time_matrix
from app.agent4.schemas import (
    Agent5HandoffPayload,
    Agent6HandoffPayload,
    DynamicReoptimizeRequest,
    ExceptionRequest,
    LocationInput,
    ReplacementVehicleRequest,
    RouteAlternative,
    RouteOptimizationRequest,
    RouteOptimizationResponse,
    StopBreakdown,
)
from app.agent4.state import Agent4State
from app.agent4.vrp_solver import solve_vrptw


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def node1_location_processing(state: Agent4State) -> Agent4State:
    """Node 1: Resolve village/mandal/district/PIN/landmark into lat/lng or halt for disambiguation."""
    req = RouteOptimizationRequest(**state["request_data"])
    settings = get_agent4_settings()

    unique_inputs: dict[str, LocationInput] = {
        req.vehicle.depot_location.location_id: req.vehicle.depot_location
    }
    if req.vehicle.return_depot_location:
        unique_inputs[req.vehicle.return_depot_location.location_id] = req.vehicle.return_depot_location

    for s in req.shipments:
        unique_inputs[s.pickup_location.location_id] = s.pickup_location
        unique_inputs[s.delivery_location.location_id] = s.delivery_location

    resolved: dict[str, dict[str, Any]] = {}
    disambig: list[dict[str, Any]] = []

    for loc_id, loc_in in unique_inputs.items():
        res, dis = await resolve_location_input(loc_in, settings=settings)
        if dis is not None:
            disambig.append(dis.model_dump())
        elif res is not None:
            resolved[loc_id] = res

    return {
        **state,
        "resolved_locations": resolved,
        "disambiguation_requests": disambig,
        "halted_for_disambiguation": len(disambig) > 0,
        "status": "disambiguation_required" if disambig else state.get("status", "proposed"),
    }


async def node2_distance_matrix(
    state: Agent4State,
    cache: Optional[RouteMatrixCache] = None,
) -> Agent4State:
    """Node 2: Compute road distance & driving-time matrices via OSRM/GraphHopper + Redis cache."""
    if state.get("halted_for_disambiguation"):
        return state

    settings = get_agent4_settings()
    resolved = state["resolved_locations"]
    node_ids = list(resolved.keys())
    locations = [resolved[nid] for nid in node_ids]

    req = RouteOptimizationRequest(**state["request_data"])
    dist_mat, dur_mat, freshness = await compute_distance_time_matrix(
        locations=locations,
        strategy=req.preferred_strategy,
        cache=cache,
        settings=settings,
    )

    strategies = [
        "best_road_accessibility",
        "fastest_time",
        "shortest_distance",
        "lowest_cost",
    ]
    # Put preferred strategy first
    if req.preferred_strategy in strategies:
        strategies.remove(req.preferred_strategy)
        strategies.insert(0, req.preferred_strategy)

    return {
        **state,
        "matrix_node_ids": node_ids,
        "distance_matrix_km": dist_mat,
        "duration_matrix_min": dur_mat,
        "data_freshness": freshness,
        "candidate_strategies": strategies,
    }


async def node3_road_compliance(state: Agent4State) -> Agent4State:
    """Node 3: Deterministic Indian road class, seasonal, weight/width, & interstate compliance."""
    if state.get("halted_for_disambiguation"):
        return state

    req = RouteOptimizationRequest(**state["request_data"])
    reopt = state.get("reoptimize_data")
    closures = list(req.active_road_closures)
    if reopt:
        closures.extend(reopt.get("closed_location_ids", []))

    resolved = state["resolved_locations"]
    locations = [resolved[nid] for nid in state["matrix_node_ids"]]

    findings, blocked_ids, rec_hub = evaluate_locations_compliance(
        locations=locations,
        vehicle=req.vehicle,
        monsoon_season=req.monsoon_season,
        festival_day=req.festival_or_market_day,
        active_road_closures=closures,
    )

    req_conf = any(f.requires_local_confirmation for f in findings)
    warnings: list[str] = list(state.get("warnings", []))
    for f in findings:
        warnings.extend(f.warnings)

    return {
        **state,
        "compliance_findings": [f.model_dump() for f in findings],
        "requires_local_confirmation": req_conf,
        "blocked_location_ids": blocked_ids,
        "transfer_hub_recommended": rec_hub,
        "warnings": list(dict.fromkeys(warnings)),
    }


async def node4_vrp_optimization(state: Agent4State) -> Agent4State:
    """Node 4: Google OR-Tools CVRP/VRPTW optimization across meaningful route strategies."""
    if state.get("halted_for_disambiguation"):
        return state

    req = RouteOptimizationRequest(**state["request_data"])
    reopt = state.get("reoptimize_data")
    traffic_mult = float(reopt.get("traffic_delay_multiplier", 1.0)) if reopt else 1.0

    node_ids = state["matrix_node_ids"]
    node_id_to_index = {nid: idx for idx, nid in enumerate(node_ids)}
    node_locations = [state["resolved_locations"][nid] for nid in node_ids]

    solutions: list[dict[str, Any]] = []
    first_infeasible = None

    for strat in state.get("candidate_strategies", ["best_road_accessibility"]):
        sol, inf = solve_vrptw(
            shipments=req.shipments,
            vehicle=req.vehicle,
            departure_time_iso=req.departure_time_iso,
            node_locations=node_locations,
            node_id_to_index=node_id_to_index,
            distance_matrix_km=state["distance_matrix_km"],
            duration_matrix_min=state["duration_matrix_min"],
            blocked_location_ids=state.get("blocked_location_ids", []),
            recommended_hub=state.get("transfer_hub_recommended"),
            strategy=strat,
            evaluate_return_route=req.evaluate_return_route,
            traffic_multiplier=traffic_mult,
        )
        if sol is not None:
            solutions.append(sol)
        elif first_infeasible is None and inf is not None:
            first_infeasible = inf.model_dump()

    if not solutions:
        return {
            **state,
            "vrp_solutions": [],
            "infeasibility_report": first_infeasible,
            "is_infeasible": True,
            "status": "infeasible",
        }

    return {
        **state,
        "vrp_solutions": solutions,
        "infeasibility_report": None,
        "is_infeasible": False,
    }


async def node5_operational_fuel_toll_estimator(state: Agent4State) -> Agent4State:
    """Node 5: Deterministic driving vs operational time split, fuel & toll estimation."""
    if state.get("halted_for_disambiguation") or state.get("is_infeasible"):
        return state

    req = RouteOptimizationRequest(**state["request_data"])
    settings = get_agent4_settings()
    avg_load = sum(s.weight_kg for s in req.shipments) / max(len(req.shipments), 1)
    findings_by_loc = {f["location_id"]: f for f in state.get("compliance_findings", [])}

    alternatives: list[dict[str, Any]] = []
    for rank_idx, sol in enumerate(state.get("vrp_solutions", []), start=1):
        stops_models: list[StopBreakdown] = []
        for st in sol["stops"]:
            loc = st["location"]
            loc_id = loc["location_id"]
            f_info = findings_by_loc.get(loc_id, {})
            stops_models.append(
                StopBreakdown(
                    stop_id=f"STP_{uuid.uuid4().hex[:8].upper()}",
                    stop_sequence=st["stop_sequence"],
                    stop_type=st["stop_type"],
                    shipment_id=st["shipment_id"],
                    location_id=loc_id,
                    location_name=loc.get("location_name", loc_id),
                    lat=loc["lat"],
                    lng=loc["lng"],
                    road_class=loc.get("road_class", "unknown"),
                    requires_local_confirmation=bool(f_info.get("requires_local_confirmation", False)),
                    earliest_window_iso=st.get("earliest_window_iso"),
                    latest_window_iso=st.get("latest_window_iso"),
                    estimated_arrival_iso=st["estimated_arrival_iso"],
                    estimated_departure_iso=st["estimated_departure_iso"],
                    driving_minutes_from_prev=st["driving_minutes_from_prev"],
                    operational_minutes=st["operational_minutes"],
                    distance_from_prev_km=st["distance_from_prev_km"],
                    weight_delta_kg=st["weight_delta_kg"],
                    volume_delta_cft=st["volume_delta_cft"],
                    remaining_weight_cap_kg=st["remaining_weight_cap_kg"],
                    remaining_volume_cap_cft=st["remaining_volume_cap_cft"],
                )
            )

        fuel = estimate_fuel(
            total_distance_km=sol["total_distance_km"],
            stops=sol["stops"],
            vehicle=req.vehicle,
            avg_load_kg=avg_load,
            settings=settings,
        )
        toll = estimate_tolls_and_fees(
            stops=sol["stops"],
            vehicle=req.vehicle,
            strategy=sol["strategy"],
        )

        alt = RouteAlternative(
            alternative_id=f"ALT_{rank_idx}_{sol['strategy'].upper()}",
            strategy=sol["strategy"],
            rank=rank_idx,
            is_multi_leg=False,
            stops=stops_models,
            total_distance_km=sol["total_distance_km"],
            estimated_driving_minutes=sol["estimated_driving_minutes"],
            estimated_operational_minutes=sol["estimated_operational_minutes"],
            estimated_total_minutes=sol["estimated_total_minutes"],
            fuel_estimate=fuel,
            toll_estimate=toll,
            requires_local_confirmation=bool(state.get("requires_local_confirmation", False)),
            data_freshness=state.get("data_freshness", "fresh"),  # type: ignore[arg-type]
            warnings=list(state.get("warnings", [])),
        )
        alternatives.append(alt.model_dump())

    recommended = alternatives[0] if alternatives else None
    final_status = "approved" if req.approved_by_agent6 else "proposed"
    if state.get("mode") == "reoptimize":
        final_status = "reoptimized"

    return {
        **state,
        "enriched_alternatives": alternatives,
        "recommended_alternative": recommended,
        "status": final_status,
    }


async def node6_dynamic_exception_handler(state: Agent4State) -> Agent4State:
    """Node 6: Handle GPS signal loss ('stale' retention), mid-transit re-optimization, and vehicle breakdown."""
    mode = state.get("mode", "optimize")
    location_status = "unknown"
    last_known = None
    replacement_req = None
    warnings = list(state.get("warnings", []))

    gps = None
    if mode == "reoptimize" and state.get("reoptimize_data"):
        gps = state["reoptimize_data"].get("gps_snapshot")
    elif mode == "exception" and state.get("exception_data"):
        gps = state["exception_data"].get("gps_snapshot")

    if gps:
        if gps.get("signal_lost") or gps.get("lat") is None or gps.get("lng") is None:
            # GPS Signal Loss Rule: retain last_known_location + timestamp, mark stale, keep route active
            location_status = "stale"
            last_known = {
                "lat": gps.get("lat"),
                "lng": gps.get("lng"),
                "timestamp_iso": gps.get("timestamp_iso"),
            }
            warnings.append(
                "GPS signal lost: retaining last_known_location with location_status='stale'; keeping last confirmed route active."
            )
            if mode == "exception" and state.get("exception_data", {}).get("exception_type") == "gps_signal_loss":
                return {
                    **state,
                    "location_status": location_status,
                    "last_known_location": last_known,
                    "warnings": list(dict.fromkeys(warnings)),
                    "status": "active",
                }
        else:
            location_status = "live"
            last_known = {
                "lat": gps["lat"],
                "lng": gps["lng"],
                "timestamp_iso": gps.get("timestamp_iso"),
            }

    if mode == "exception" and state.get("exception_data"):
        exc = ExceptionRequest(**state["exception_data"])
        if exc.exception_type in ("vehicle_breakdown", "emergency_diversion"):
            lat = exc.gps_snapshot.lat or exc.original_request.vehicle.depot_location.lat or 16.5062
            lng = exc.gps_snapshot.lng or exc.original_request.vehicle.depot_location.lng or 80.6480
            hub = get_nearest_transfer_hub(lat, lng)
            rem_weight = sum(s.weight_kg for s in exc.original_request.shipments)
            rem_vol = sum(s.volume_cft for s in exc.original_request.shipments)
            rep = ReplacementVehicleRequest(
                route_id=exc.route_id,
                failed_vehicle_id=exc.original_request.vehicle.vehicle_id,
                failed_transporter_id=exc.original_request.vehicle.transporter_id,
                diversion_hub_name=hub["village_or_panchayat"],
                diversion_hub_lat=hub["lat"],
                diversion_hub_lng=hub["lng"],
                remaining_weight_kg=rem_weight,
                remaining_volume_cft=rem_vol,
                remaining_shipment_ids=[s.shipment_id for s in exc.original_request.shipments],
            )
            replacement_req = rep.model_dump()
            warnings.append(
                f"Vehicle breakdown/diversion: transfer at {hub['village_or_panchayat']} ({hub['distance_km']} km away); "
                "replacement vehicle request emitted to Agent 3."
            )
            return {
                **state,
                "location_status": location_status,
                "last_known_location": last_known,
                "replacement_vehicle_request": replacement_req,
                "warnings": list(dict.fromkeys(warnings)),
                "status": "diverted_breakdown",
            }

    return {
        **state,
        "location_status": location_status,
        "last_known_location": last_known,
        "replacement_vehicle_request": replacement_req,
        "warnings": list(dict.fromkeys(warnings)),
    }


async def node7_llm_explainer(state: Agent4State) -> Agent4State:
    """Node 7: Generate verbatim-accurate plain-English explanation of route trade-offs & uncertainties."""
    settings = get_agent4_settings()
    explanation = generate_route_explanation(
        status=state.get("status", "proposed"),
        recommended=state.get("recommended_alternative"),
        alternatives=state.get("enriched_alternatives", []),
        warnings=state.get("warnings", []),
        infeasibility=state.get("infeasibility_report"),
        disambiguation=state.get("disambiguation_requests"),
        replacement_request=state.get("replacement_vehicle_request"),
        settings=settings,
    )
    return {**state, "explanation": explanation}


async def node8_persist_and_handoff(
    state: Agent4State,
    db: Optional[Session] = None,
) -> Agent4State:
    """Node 8: Persist route, stops, revisions & history in PostgreSQL and build Agent 5 & 6 handoffs."""
    route_id = state.get("route_id") or f"RTE_{uuid.uuid4().hex[:10].upper()}"
    reference_id = state["reference_id"]
    status = state.get("status", "proposed")
    rec = state.get("recommended_alternative")
    alts = state.get("enriched_alternatives", [])
    freshness = state.get("data_freshness", "fresh")

    agent5_payload = Agent5HandoffPayload(
        route_id=route_id,
        reference_id=reference_id,
        status=status,  # type: ignore[arg-type]
        ranked_alternatives=[RouteAlternative(**a) for a in alts],
        infeasibility=state.get("infeasibility_report"),
        data_freshness=freshness,  # type: ignore[arg-type]
    ).model_dump()

    agent6_payload = Agent6HandoffPayload(
        route_id=route_id,
        reference_id=reference_id,
        status=status,  # type: ignore[arg-type]
        recommended_route=RouteAlternative(**rec) if rec else None,
        disambiguation_requests=state.get("disambiguation_requests", []),
        infeasibility=state.get("infeasibility_report"),
        compliance_findings=state.get("compliance_findings", []),
        replacement_vehicle_request=state.get("replacement_vehicle_request"),
        location_status=state.get("location_status", "unknown"),  # type: ignore[arg-type]
        last_known_location=state.get("last_known_location"),
        data_freshness=freshness,  # type: ignore[arg-type]
        warnings=state.get("warnings", []),
        explanation=state.get("explanation", ""),
    ).model_dump()

    response_obj = RouteOptimizationResponse(
        route_id=route_id,
        reference_id=reference_id,
        status=status,  # type: ignore[arg-type]
        disambiguation_requests=state.get("disambiguation_requests", []),
        infeasibility=state.get("infeasibility_report"),
        recommended_route=RouteAlternative(**rec) if rec else None,
        alternatives=[RouteAlternative(**a) for a in alts],
        compliance_findings=state.get("compliance_findings", []),
        replacement_vehicle_request=state.get("replacement_vehicle_request"),
        location_status=state.get("location_status", "unknown"),  # type: ignore[arg-type]
        last_known_location=state.get("last_known_location"),
        data_freshness=freshness,  # type: ignore[arg-type]
        warnings=state.get("warnings", []),
        explanation=state.get("explanation", ""),
        agent5_handoff=agent5_payload,
        agent6_handoff=agent6_payload,
    ).model_dump()

    if db is not None:
        req = RouteOptimizationRequest(**state["request_data"])
        existing = db.get(RouteRecord, route_id)
        prev_dist = existing.total_distance_km if existing else None
        prev_eta = existing.estimated_total_minutes if existing else None

        if existing is None:
            existing = RouteRecord(
                route_id=route_id,
                reference_id=reference_id,
                vehicle_id=req.vehicle.vehicle_id,
                transporter_id=req.vehicle.transporter_id,
                vehicle_type=req.vehicle.vehicle_type,
            )
            db.add(existing)
        else:
            # Replace stops on re-optimization
            existing.stops.clear()

        existing.status = status
        existing.selected_strategy = rec["strategy"] if rec else req.preferred_strategy
        existing.total_distance_km = rec["total_distance_km"] if rec else 0.0
        existing.estimated_driving_minutes = rec["estimated_driving_minutes"] if rec else 0.0
        existing.estimated_operational_minutes = rec["estimated_operational_minutes"] if rec else 0.0
        existing.estimated_total_minutes = rec["estimated_total_minutes"] if rec else 0.0
        existing.estimated_fuel_liters = rec["fuel_estimate"]["estimated_liters_or_kg"] if rec else None
        existing.estimated_fuel_cost_inr = rec["fuel_estimate"]["estimated_fuel_cost_inr"] if rec else None
        existing.estimated_toll_inr = rec["toll_estimate"]["estimated_toll_inr"] if rec else None
        existing.toll_inclusion_status = rec["toll_estimate"]["toll_inclusion_status"] if rec else req.vehicle.toll_inclusion_status
        existing.requires_local_confirmation = bool(state.get("requires_local_confirmation", False))
        existing.data_freshness = freshness
        existing.location_status = state.get("location_status", "unknown")
        lk = state.get("last_known_location")
        if lk:
            existing.last_known_lat = lk.get("lat")
            existing.last_known_lng = lk.get("lng")
        existing.alternatives_json = alts
        existing.warnings_json = state.get("warnings", [])
        existing.explanation = state.get("explanation", "")
        existing.handoff_agent5_payload = agent5_payload
        existing.handoff_agent6_payload = agent6_payload

        if rec:
            for st in rec.get("stops", []):
                existing.stops.append(
                    RouteStopRecord(
                        stop_id=st["stop_id"],
                        route_id=route_id,
                        stop_sequence=st["stop_sequence"],
                        stop_type=st["stop_type"],
                        shipment_id=st.get("shipment_id"),
                        location_name=st["location_name"],
                        lat=st["lat"],
                        lng=st["lng"],
                        road_class=st["road_class"],
                        requires_local_confirmation=st["requires_local_confirmation"],
                        earliest_window_iso=st.get("earliest_window_iso"),
                        latest_window_iso=st.get("latest_window_iso"),
                        estimated_arrival_iso=st["estimated_arrival_iso"],
                        estimated_departure_iso=st["estimated_departure_iso"],
                        driving_minutes_from_prev=st["driving_minutes_from_prev"],
                        operational_minutes=st["operational_minutes"],
                        distance_from_prev_km=st["distance_from_prev_km"],
                        weight_delta_kg=st["weight_delta_kg"],
                        volume_delta_cft=st["volume_delta_cft"],
                        remaining_weight_cap_kg=st["remaining_weight_cap_kg"],
                        remaining_volume_cap_cft=st["remaining_volume_cap_cft"],
                    )
                )

        rev_num = len(existing.revisions) + 1
        trigger = "initial_optimization"
        reason = "Initial multi-stop route optimization"
        if state.get("mode") == "reoptimize" and state.get("reoptimize_data"):
            trigger = state["reoptimize_data"].get("trigger_type", "pickup_delivery_change")
            reason = state["reoptimize_data"].get("reason", "Dynamic re-optimization")
        elif state.get("mode") == "exception" and state.get("exception_data"):
            trigger = state["exception_data"].get("exception_type", "vehicle_breakdown")
            reason = state["exception_data"].get("reason", "Exception handled")

        existing.revisions.append(
            RouteRevisionRecord(
                revision_id=f"REV_{uuid.uuid4().hex[:8].upper()}",
                route_id=route_id,
                revision_number=rev_num,
                trigger_type=trigger,
                revision_reason=reason,
                previous_distance_km=prev_dist,
                revised_distance_km=existing.total_distance_km,
                previous_eta_minutes=prev_eta,
                revised_eta_minutes=existing.estimated_total_minutes,
                location_status=existing.location_status,
                snapshot_json={"status": status, "warnings": existing.warnings_json},
            )
        )
        existing.history_entries.append(
            RouteHistoryRecord(
                history_id=f"HIS_{uuid.uuid4().hex[:8].upper()}",
                route_id=route_id,
                reference_id=reference_id,
                event_type=trigger,
                estimated_distance_km=existing.total_distance_km,
                estimated_duration_minutes=existing.estimated_total_minutes,
                notes=reason,
            )
        )
        db.commit()

    return {
        **state,
        "route_id": route_id,
        "agent5_handoff": agent5_payload,
        "agent6_handoff": agent6_payload,
        "final_response": response_obj,
    }
