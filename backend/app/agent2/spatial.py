"""Spatial & time-window clustering using PostGIS-compatible math, OSRM, and scikit-learn."""

from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from typing import Iterable

import httpx
import numpy as np
from sklearn.cluster import DBSCAN

from app.agent2.config import Agent2Settings, get_agent2_settings
from app.agent2.schemas import CandidateCluster, CompatibilityBreakdown, PendingShipment
from app.database import haversine_km

logger = logging.getLogger("agent2.spatial")


def parse_iso(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def osrm_route_distance_km(
    waypoints: list[tuple[float, float]],
    settings: Agent2Settings | None = None,
) -> float:
    """Compute driving route distance in km via OSRM, with deterministic road-factor fallback."""
    cfg = settings or get_agent2_settings()
    if len(waypoints) < 2:
        return 0.0

    if cfg.enable_osrm_http:
        coords_str = ";".join(f"{lng},{lat}" for lat, lng in waypoints)
        url = f"{cfg.osrm_base_url.rstrip('/')}/route/v1/driving/{coords_str}?overview=false"
        try:
            with httpx.Client(timeout=cfg.osrm_timeout_seconds) as client:
                resp = client.get(url)
                resp.raise_for_status()
                data = resp.json()
                routes = data.get("routes") or []
                if routes:
                    return round(float(routes[0]["distance"]) / 1000.0, 3)
        except Exception as exc:
            logger.debug("OSRM unavailable, using haversine road-factor fallback: %s", exc)

    total_km = 0.0
    for (lat1, lng1), (lat2, lng2) in zip(waypoints, waypoints[1:]):
        total_km += haversine_km(lat1, lng1, lat2, lng2) * cfg.road_circuity_factor
    return round(total_km, 3)


def _bearing_vector(s: PendingShipment) -> tuple[float, float]:
    dlat = s.destination_coords.lat - s.pickup_coords.lat
    dlng = s.destination_coords.lng - s.pickup_coords.lng
    norm = math.hypot(dlat, dlng)
    if norm < 1e-9:
        return (0.0, 0.0)
    return (dlat / norm, dlng / norm)


def _cosine_sim(v1: tuple[float, float], v2: tuple[float, float]) -> float:
    dot = v1[0] * v2[0] + v1[1] * v2[1]
    return max(-1.0, min(1.0, dot))


def _time_overlap_ratio(shipments: list[PendingShipment]) -> float:
    if len(shipments) < 2:
        return 1.0
    starts = [parse_iso(s.earliest_pickup_iso).timestamp() for s in shipments]
    ends = [parse_iso(s.latest_delivery_iso).timestamp() for s in shipments]
    overlap_start = max(starts)
    overlap_end = min(ends)
    if overlap_end <= overlap_start:
        return 0.0
    union_start = min(starts)
    union_end = max(ends)
    union_span = max(1.0, union_end - union_start)
    return round(min(1.0, (overlap_end - overlap_start) / union_span), 4)


def estimate_shared_route_km(
    shipments: list[PendingShipment],
    settings: Agent2Settings | None = None,
) -> tuple[float, float, float]:
    """Return (direct_baseline_km, shared_route_km, detour_km) for a group of shipments."""
    cfg = settings or get_agent2_settings()
    if not shipments:
        return (0.0, 0.0, 0.0)
    if len(shipments) == 1:
        s = shipments[0]
        d = osrm_route_distance_km(
            [(s.pickup_coords.lat, s.pickup_coords.lng), (s.destination_coords.lat, s.destination_coords.lng)],
            cfg,
        )
        return (d, d, 0.0)

    # Order pickups by nearest-neighbor from the first shipment, then destinations similarly
    pickups = [(s.pickup_coords.lat, s.pickup_coords.lng) for s in shipments]
    dests = [(s.destination_coords.lat, s.destination_coords.lng) for s in shipments]

    def _nn_order(pts: list[tuple[float, float]], start_pt: tuple[float, float]) -> list[tuple[float, float]]:
        remaining = list(pts)
        ordered: list[tuple[float, float]] = []
        curr = start_pt
        while remaining:
            nxt = min(remaining, key=lambda p: haversine_km(curr[0], curr[1], p[0], p[1]))
            ordered.append(nxt)
            remaining.remove(nxt)
            curr = nxt
        return ordered

    ordered_pickups = _nn_order(pickups, pickups[0])
    ordered_dests = _nn_order(dests, ordered_pickups[-1])
    shared_km = osrm_route_distance_km(ordered_pickups + ordered_dests, cfg)

    direct_km_list = [
        osrm_route_distance_km(
            [(s.pickup_coords.lat, s.pickup_coords.lng), (s.destination_coords.lat, s.destination_coords.lng)],
            cfg,
        )
        for s in shipments
    ]
    direct_baseline_km = max(direct_km_list) if direct_km_list else 0.0
    detour_km = round(max(0.0, shared_km - direct_baseline_km), 3)
    return (round(direct_baseline_km, 3), round(shared_km, 3), detour_km)


def compute_compatibility_score(
    shipments: list[PendingShipment],
    settings: Agent2Settings | None = None,
) -> tuple[CompatibilityBreakdown, float, float, float]:
    """Compute weighted compatibility score and route metrics for a candidate group."""
    cfg = settings or get_agent2_settings()
    if len(shipments) < 2:
        d, sh, det = estimate_shared_route_km(shipments, cfg)
        return (
            CompatibilityBreakdown(
                pickup_proximity_score=1.0,
                destination_proximity_score=1.0,
                corridor_overlap_score=1.0,
                detour_distance_score=1.0,
                time_window_overlap_score=1.0,
                weighted_score=1.0,
            ),
            d,
            sh,
            det,
        )

    max_pickup_km = 0.0
    max_dest_km = 0.0
    corridor_sims: list[float] = []
    for i in range(len(shipments)):
        for j in range(i + 1, len(shipments)):
            a, b = shipments[i], shipments[j]
            max_pickup_km = max(
                max_pickup_km,
                haversine_km(a.pickup_coords.lat, a.pickup_coords.lng, b.pickup_coords.lat, b.pickup_coords.lng),
            )
            max_dest_km = max(
                max_dest_km,
                haversine_km(
                    a.destination_coords.lat,
                    a.destination_coords.lng,
                    b.destination_coords.lat,
                    b.destination_coords.lng,
                ),
            )
            sim = _cosine_sim(_bearing_vector(a), _bearing_vector(b))
            corridor_sims.append((sim + 1.0) / 2.0)

    pickup_score = max(0.0, min(1.0, 1.0 - (max_pickup_km / max(1.0, cfg.max_pickup_radius_km))))
    dest_score = max(0.0, min(1.0, 1.0 - (max_dest_km / max(1.0, cfg.max_destination_radius_km))))
    corridor_score = sum(corridor_sims) / len(corridor_sims) if corridor_sims else 1.0

    direct_km, shared_km, detour_km = estimate_shared_route_km(shipments, cfg)
    detour_ratio = detour_km / max(1.0, direct_km)
    detour_score = max(0.0, min(1.0, 1.0 - (detour_ratio / max(0.1, cfg.max_detour_ratio))))
    time_score = _time_overlap_ratio(shipments)

    weighted = (
        cfg.weight_pickup_proximity * pickup_score
        + cfg.weight_destination_proximity * dest_score
        + cfg.weight_corridor_overlap * corridor_score
        + cfg.weight_detour_distance * detour_score
        + cfg.weight_time_window_overlap * time_score
    )

    breakdown = CompatibilityBreakdown(
        pickup_proximity_score=round(pickup_score, 4),
        destination_proximity_score=round(dest_score, 4),
        corridor_overlap_score=round(corridor_score, 4),
        detour_distance_score=round(detour_score, 4),
        time_window_overlap_score=round(time_score, 4),
        weighted_score=round(weighted, 4),
    )
    return breakdown, direct_km, shared_km, detour_km


def cluster_shipments_spatial_time(
    shipments: list[PendingShipment],
    settings: Agent2Settings | None = None,
) -> tuple[list[CandidateCluster], list[str]]:
    """Use scikit-learn DBSCAN on pairwise spatial + corridor + time-window distance."""
    cfg = settings or get_agent2_settings()
    if not shipments:
        return ([], [])
    if len(shipments) == 1:
        return ([], [shipments[0].shipment_id])

    n = len(shipments)
    dist_matrix = np.zeros((n, n), dtype=float)

    for i in range(n):
        for j in range(i + 1, n):
            a, b = shipments[i], shipments[j]
            p_km = haversine_km(a.pickup_coords.lat, a.pickup_coords.lng, b.pickup_coords.lat, b.pickup_coords.lng)
            d_km = haversine_km(
                a.destination_coords.lat,
                a.destination_coords.lng,
                b.destination_coords.lat,
                b.destination_coords.lng,
            )
            p_norm = p_km / max(1.0, cfg.max_pickup_radius_km)
            d_norm = d_km / max(1.0, cfg.max_destination_radius_km)
            sim = _cosine_sim(_bearing_vector(a), _bearing_vector(b))
            corridor_penalty = 0.0 if sim >= 0.4 else 2.5
            time_overlap = _time_overlap_ratio([a, b])
            time_penalty = 0.0 if time_overlap > 0.05 else 2.5

            pair_dist = max(p_norm, d_norm) + corridor_penalty + time_penalty
            dist_matrix[i, j] = pair_dist
            dist_matrix[j, i] = pair_dist

    labels = DBSCAN(eps=1.0, min_samples=2, metric="precomputed").fit_predict(dist_matrix)

    clusters_map: dict[int, list[PendingShipment]] = {}
    unclustered_ids: list[str] = []
    for idx, lbl in enumerate(labels):
        if lbl == -1:
            unclustered_ids.append(shipments[idx].shipment_id)
        else:
            clusters_map.setdefault(int(lbl), []).append(shipments[idx])

    candidate_clusters: list[CandidateCluster] = []
    for lbl, group in sorted(clusters_map.items()):
        breakdown, direct_km, shared_km, detour_km = compute_compatibility_score(group, cfg)
        if breakdown.weighted_score < cfg.min_compatibility_score:
            unclustered_ids.extend(s.shipment_id for s in group)
            continue
        pickup_names = sorted({s.pickup_name or s.business_id for s in group})
        dest_names = sorted({s.destination_name or "Destination" for s in group})
        corridor_label = f"{pickup_names[0]} -> {dest_names[0]}"
        candidate_clusters.append(
            CandidateCluster(
                cluster_id=f"CLU_{lbl + 1:03d}",
                shipment_ids=[s.shipment_id for s in group],
                corridor_label=corridor_label,
                compatibility=breakdown,
                estimated_direct_km=direct_km,
                estimated_shared_km=shared_km,
                detour_km=detour_km,
            )
        )

    return candidate_clusters, unclustered_ids
