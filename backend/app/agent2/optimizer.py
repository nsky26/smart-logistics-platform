"""Node 4 (Google OR-Tools CP-SAT packing) and Node 5 (Cost & Wait-Time Evaluator)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Iterable

from ortools.sat.python import cp_model

from app.agent2.config import Agent2Settings, DEFAULT_VEHICLE_TIERS, get_agent2_settings
from app.agent2.schemas import (
    CandidateCluster,
    IncompatiblePair,
    PackedGroupCandidate,
    PendingShipment,
    UngroupedShipment,
    VehicleTier,
)
from app.agent2.spatial import estimate_shared_route_km, osrm_route_distance_km, parse_iso


def pack_cluster_with_ortools(
    cluster: CandidateCluster,
    shipments_by_id: dict[str, PendingShipment],
    incompatible_pairs: list[IncompatiblePair],
    loading_notes: list[str],
    vehicle_tiers: list[VehicleTier] | None = None,
    group_counter_start: int = 1,
    settings: Agent2Settings | None = None,
) -> tuple[list[PackedGroupCandidate], list[tuple[PendingShipment, str]]]:
    """Pack compatible shipments in a cluster into vehicle tiers using Google OR-Tools CP-SAT."""
    cfg = settings or get_agent2_settings()
    tiers = sorted(vehicle_tiers or DEFAULT_VEHICLE_TIERS, key=lambda t: t.max_weight_kg)
    items = [shipments_by_id[sid] for sid in cluster.shipment_ids if sid in shipments_by_id]

    if len(items) < 2:
        return ([], [(s, "insufficient_cluster_members") for s in items])

    # Build candidate vehicle bins: up to len(items) bins across tiers
    # For each tier we allow up to 2 bins so OR-Tools can split incompatible/heavy loads cleanly
    bins: list[VehicleTier] = []
    for tier in tiers:
        bins.extend([tier, tier])

    model = cp_model.CpModel()
    num_items = len(items)
    num_bins = len(bins)

    x = {(i, b): model.NewBoolVar(f"x_{i}_{b}") for i in range(num_items) for b in range(num_bins)}
    y = {b: model.NewBoolVar(f"y_{b}") for b in range(num_bins)}

    # Each shipment assigned to at most one bin
    for i in range(num_items):
        model.Add(sum(x[(i, b)] for b in range(num_bins)) <= 1)

    # Link x and y + enforce hard weight & volume capacity constraints (scaled by 100)
    for b, tier in enumerate(bins):
        cap_w = int(round(tier.max_weight_kg * 100))
        cap_v = int(round(tier.max_volume_cft * 100))
        model.Add(
            sum(int(round(items[i].weight_kg * 100)) * x[(i, b)] for i in range(num_items))
            <= cap_w * y[b]
        )
        model.Add(
            sum(int(round(items[i].volume_cft * 100)) * x[(i, b)] for i in range(num_items))
            <= cap_v * y[b]
        )
        for i in range(num_items):
            model.Add(x[(i, b)] <= y[b])

    # Enforce incompatible_pairs exclusions
    id_to_idx = {items[i].shipment_id: i for i in range(num_items)}
    for pair in incompatible_pairs:
        if pair.shipment_a in id_to_idx and pair.shipment_b in id_to_idx:
            ia, ib = id_to_idx[pair.shipment_a], id_to_idx[pair.shipment_b]
            for b in range(num_bins):
                model.Add(x[(ia, b)] + x[(ib, b)] <= 1)

    # Enforce deadline/time-window compatibility within each bin
    for i in range(num_items):
        for j in range(i + 1, num_items):
            start_max = max(parse_iso(items[i].earliest_pickup_iso), parse_iso(items[j].earliest_pickup_iso))
            end_min = min(parse_iso(items[i].latest_delivery_iso), parse_iso(items[j].latest_delivery_iso))
            if end_min <= start_max:
                for b in range(num_bins):
                    model.Add(x[(i, b)] + x[(j, b)] <= 1)

    # Objective: maximize packed weight & count, while minimizing vehicle fixed cost
    # Scale packed reward high so compatible items are always consolidated when feasible
    packed_reward = sum(
        (100_000 + int(round(items[i].weight_kg * 100))) * x[(i, b)]
        for i in range(num_items)
        for b in range(num_bins)
    )
    vehicle_penalty = sum(int(round(bins[b].base_cost_inr * 10)) * y[b] for b in range(num_bins))
    # Small bonus for consolidating >=2 items into fewer bins
    bin_count_penalty = sum(5_000 * y[b] for b in range(num_bins))
    model.Maximize(packed_reward - vehicle_penalty - bin_count_penalty)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 3.0
    status = solver.Solve(model)

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return ([], [(s, "ortools_infeasible") for s in items])

    packed_groups: list[PackedGroupCandidate] = []
    rejected_or_single: list[tuple[PendingShipment, str]] = []
    assigned_ids: set[str] = set()
    counter = group_counter_start

    incompat_ids = {p.shipment_a for p in incompatible_pairs} | {p.shipment_b for p in incompatible_pairs}

    for b, tier in enumerate(bins):
        if solver.Value(y[b]) == 0:
            continue
        bin_items = [items[i] for i in range(num_items) if solver.Value(x[(i, b)]) == 1]
        if len(bin_items) < 2:
            continue

        total_w = round(sum(s.weight_kg for s in bin_items), 2)
        total_v = round(sum(s.volume_cft for s in bin_items), 2)
        if total_w > tier.max_weight_kg or total_v > tier.max_volume_cft:
            for s in bin_items:
                rejected_or_single.append((s, "capacity_exceeded"))
            continue

        _, shared_km, detour_km = estimate_shared_route_km(bin_items, cfg)
        earliest_pickup = max(parse_iso(s.earliest_pickup_iso) for s in bin_items).isoformat()
        latest_delivery = min(parse_iso(s.latest_delivery_iso) for s in bin_items).isoformat()

        packed_groups.append(
            PackedGroupCandidate(
                consolidation_id=f"GRP_{counter:04d}",
                cluster_id=cluster.cluster_id,
                shipment_ids=[s.shipment_id for s in bin_items],
                vehicle_tier=tier.tier_name,
                vehicle_capacity_kg=tier.max_weight_kg,
                vehicle_capacity_cft=tier.max_volume_cft,
                total_weight_kg=total_w,
                total_volume_cft=total_v,
                weight_utilization_pct=round((total_w / tier.max_weight_kg) * 100.0, 2),
                volume_utilization_pct=round((total_v / tier.max_volume_cft) * 100.0, 2),
                corridor_label=cluster.corridor_label,
                estimated_route_km=shared_km,
                detour_km=detour_km,
                compatibility_score=cluster.compatibility.weighted_score,
                earliest_pickup_iso=earliest_pickup,
                latest_delivery_iso=latest_delivery,
                loading_notes=list(loading_notes),
                status="proposed",
            )
        )
        assigned_ids.update(s.shipment_id for s in bin_items)
        counter += 1

    for s in items:
        if s.shipment_id not in assigned_ids:
            reason = "safety_incompatible" if s.shipment_id in incompat_ids else "capacity_or_deadline_unpacked"
            rejected_or_single.append((s, reason))

    return packed_groups, rejected_or_single


def _compute_wait_recommendation(
    priorities: Iterable[str],
    latest_delivery_iso: str,
    utilization_pct: float,
    now: datetime,
    settings: Agent2Settings,
    force_check: bool = False,
) -> tuple[str, str | None]:
    """Never delay urgent shipments; recommend wait_for_more_shipments only when slack & under-utilized."""
    if any(p == "urgent" for p in priorities):
        return ("dispatch_now", None)

    if not force_check and utilization_pct >= settings.under_utilization_threshold_pct:
        return ("dispatch_now", None)

    deadline = parse_iso(latest_delivery_iso)
    slack_hours = (deadline - now).total_seconds() / 3600.0
    if slack_hours >= settings.min_slack_hours_for_wait:
        wait_hours = min(settings.max_wait_hours, slack_hours * settings.wait_window_fraction)
        wait_until = (now + timedelta(hours=round(wait_hours, 2))).isoformat()
        return ("wait_for_more_shipments", wait_until)

    return ("dispatch_now", None)


def evaluate_costs_and_wait_times(
    packed_groups: list[PackedGroupCandidate],
    ungrouped_pairs: list[tuple[PendingShipment, str]],
    shipments_by_id: dict[str, PendingShipment],
    reference_time_iso: str | None = None,
    vehicle_tiers: list[VehicleTier] | None = None,
    settings: Agent2Settings | None = None,
) -> tuple[list[PackedGroupCandidate], list[UngroupedShipment], list[str]]:
    """Node 5: Evaluate cost savings, dissolve unprofitable/high-detour groups, and set wait-time advice."""
    cfg = settings or get_agent2_settings()
    tiers_by_name = {t.tier_name: t for t in (vehicle_tiers or DEFAULT_VEHICLE_TIERS)}
    now = parse_iso(reference_time_iso) if reference_time_iso else datetime.now(timezone.utc)

    surviving_groups: list[PackedGroupCandidate] = []
    dissolved_ids: list[str] = []
    extra_ungrouped: list[tuple[PendingShipment, str]] = list(ungrouped_pairs)

    for grp in packed_groups:
        members = [shipments_by_id[sid] for sid in grp.shipment_ids if sid in shipments_by_id]
        tier = tiers_by_name.get(grp.vehicle_tier)
        if not members or not tier:
            dissolved_ids.append(grp.consolidation_id)
            continue

        direct_distances = [
            osrm_route_distance_km(
                [
                    (s.pickup_coords.lat, s.pickup_coords.lng),
                    (s.destination_coords.lat, s.destination_coords.lng),
                ],
                cfg,
            )
            for s in members
        ]
        separate_cost = round(
            sum(cfg.separate_base_cost_inr + cfg.separate_per_km_inr * d for d in direct_distances),
            2,
        )
        shared_cost = round(tier.base_cost_inr + tier.per_km_cost_inr * grp.estimated_route_km, 2)
        savings = round(separate_cost - shared_cost, 2)

        max_direct = max(direct_distances) if direct_distances else 1.0
        detour_ratio = grp.detour_km / max(1.0, max_direct)

        if savings <= 0:
            dissolved_ids.append(grp.consolidation_id)
            for s in members:
                extra_ungrouped.append((s, "no_net_savings"))
            continue

        if detour_ratio > cfg.max_detour_ratio:
            dissolved_ids.append(grp.consolidation_id)
            for s in members:
                extra_ungrouped.append((s, "excessive_detour"))
            continue

        max_util = max(grp.weight_utilization_pct, grp.volume_utilization_pct)
        rec, wait_until = _compute_wait_recommendation(
            priorities=[s.priority for s in members],
            latest_delivery_iso=grp.latest_delivery_iso or members[0].latest_delivery_iso,
            utilization_pct=max_util,
            now=now,
            settings=cfg,
            force_check=False,
        )

        grp.estimated_separate_cost = separate_cost
        grp.estimated_shared_cost = shared_cost
        grp.estimated_savings = savings
        grp.dispatch_recommendation = rec  # type: ignore[assignment]
        grp.wait_until_iso = wait_until
        surviving_groups.append(grp)

    ungrouped_models: list[UngroupedShipment] = []
    seen_ungrouped: set[str] = set()
    for s, reason_code in extra_ungrouped:
        if s.shipment_id in seen_ungrouped:
            continue
        seen_ungrouped.add(s.shipment_id)
        rec, wait_until = _compute_wait_recommendation(
            priorities=[s.priority],
            latest_delivery_iso=s.latest_delivery_iso,
            utilization_pct=0.0,
            now=now,
            settings=cfg,
            force_check=True,
        )
        ungrouped_models.append(
            UngroupedShipment(
                shipment_id=s.shipment_id,
                business_id=s.business_id,
                product_type=s.product_type,
                weight_kg=s.weight_kg,
                volume_cft=s.volume_cft,
                priority=s.priority,
                latest_delivery_iso=s.latest_delivery_iso,
                dispatch_recommendation=rec,  # type: ignore[assignment]
                wait_until_iso=wait_until,
                reason_code=reason_code,
            )
        )

    return surviving_groups, ungrouped_models, dissolved_ids
