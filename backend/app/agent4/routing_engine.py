"""Node 2 Engine: OSRM / Pluggable GraphHopper Routing & Redis Matrix Cache."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any, Optional

import httpx

from app.agent4.config import Agent4Settings, get_agent4_settings
from app.database import haversine_km

logger = logging.getLogger("agent4.routing_engine")


class RouteMatrixCache:
    """Redis cache for distance/duration matrices with stale-data fallback."""

    def __init__(self, settings: Optional[Agent4Settings] = None):
        self.settings = settings or get_agent4_settings()
        self._memory: dict[str, tuple[float, float, str]] = {}  # key -> (fresh_until, stale_until, json_str)
        self._redis = None
        if self.settings.enable_redis:
            try:
                import redis  # type: ignore

                client = redis.Redis.from_url(self.settings.redis_url, decode_responses=True)
                client.ping()
                self._redis = client
            except Exception as exc:
                logger.warning("Redis unavailable, using in-memory matrix cache: %s", exc)
                self._redis = None

    @staticmethod
    def build_key(coords: list[tuple[float, float]], provider: str, strategy: str) -> str:
        raw = json.dumps({"coords": [[round(a, 5), round(b, 5)] for a, b in coords], "provider": provider, "strategy": strategy})
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
        return f"agent4:matrix:{digest}"

    def get_with_freshness(self, key: str) -> tuple[Optional[dict[str, Any]], str]:
        """Return (cached_payload, freshness_status) where freshness is 'fresh' or 'stale'."""
        now = time.time()
        if self._redis is not None:
            raw = self._redis.get(key)
            if not raw:
                return None, "fresh"
            payload = json.loads(raw)
            fresh_until = float(payload.get("_fresh_until", 0))
            return payload, ("fresh" if now <= fresh_until else "stale")

        entry = self._memory.get(key)
        if not entry:
            return None, "fresh"
        fresh_until, stale_until, raw = entry
        if now > stale_until:
            self._memory.pop(key, None)
            return None, "fresh"
        payload = json.loads(raw)
        return payload, ("fresh" if now <= fresh_until else "stale")

    def set(self, key: str, payload: dict[str, Any], force_stale_for_test: bool = False) -> None:
        now = time.time()
        fresh_until = (now - 10.0) if force_stale_for_test else (now + self.settings.matrix_cache_ttl_seconds)
        stale_until = now + self.settings.matrix_stale_max_seconds
        enriched = {**payload, "_fresh_until": fresh_until}
        raw = json.dumps(enriched)
        if self._redis is not None:
            self._redis.set(key, raw, ex=self.settings.matrix_stale_max_seconds)
            return
        self._memory[key] = (fresh_until, stale_until, raw)


def _offline_indian_road_matrix(
    locations: list[dict[str, Any]],
    strategy: str = "best_road_accessibility",
) -> tuple[list[list[float]], list[list[float]]]:
    """Deterministic Indian rural/highway circuity fallback when OSRM/GraphHopper is offline."""
    n = len(locations)
    dist_mat = [[0.0] * n for _ in range(n)]
    dur_mat = [[0.0] * n for _ in range(n)]

    # Circuity and average speed by road class & strategy
    speed_by_class = {
        "nh": 55.0,
        "sh": 45.0,
        "district": 38.0,
        "rural_paved": 30.0,
        "village_unpaved": 20.0,
        "unknown": 32.0,
    }
    circuity_by_strategy = {
        "shortest_distance": 1.18,
        "fastest_time": 1.24,
        "lowest_cost": 1.22,
        "best_road_accessibility": 1.28,
    }
    circuity = circuity_by_strategy.get(strategy, 1.24)

    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            straight = haversine_km(
                locations[i]["lat"], locations[i]["lng"],
                locations[j]["lat"], locations[j]["lng"],
            )
            road_km = round(max(0.5, straight * circuity), 2)
            rc_i = locations[i].get("road_class", "unknown")
            rc_j = locations[j].get("road_class", "unknown")
            avg_speed = (speed_by_class.get(rc_i, 32.0) + speed_by_class.get(rc_j, 32.0)) / 2.0
            if strategy == "fastest_time":
                avg_speed *= 1.08
            elif strategy == "best_road_accessibility" and ("village_unpaved" in (rc_i, rc_j)):
                # Slightly longer distance on safer paved detour, better effective speed
                road_km = round(road_km * 1.06, 2)
                avg_speed = max(avg_speed, 26.0)
            minutes = round((road_km / max(avg_speed, 10.0)) * 60.0, 1)
            dist_mat[i][j] = road_km
            dur_mat[i][j] = minutes

    return dist_mat, dur_mat


async def _fetch_osrm_matrix(
    coords: list[tuple[float, float]],
    settings: Agent4Settings,
) -> Optional[tuple[list[list[float]], list[list[float]]]]:
    if not settings.allow_live_routing_http:
        return None
    coord_str = ";".join(f"{lng},{lat}" for lat, lng in coords)
    url = f"{settings.osrm_base_url}/table/v1/driving/{coord_str}"
    try:
        async with httpx.AsyncClient(timeout=settings.routing_timeout_seconds) as client:
            resp = await client.get(url, params={"annotations": "distance,duration"})
            resp.raise_for_status()
            data = resp.json()
            if data.get("code") != "Ok":
                return None
            dists_km = [[round((v or 0.0) / 1000.0, 2) for v in row] for row in data["distances"]]
            durs_min = [[round((v or 0.0) / 60.0, 1) for v in row] for row in data["durations"]]
            return dists_km, durs_min
    except Exception as exc:
        logger.warning("OSRM matrix fetch failed: %s", exc)
        return None


async def _fetch_graphhopper_matrix(
    coords: list[tuple[float, float]],
    settings: Agent4Settings,
) -> Optional[tuple[list[list[float]], list[list[float]]]]:
    if not settings.allow_live_routing_http:
        return None
    url = f"{settings.graphhopper_base_url}/matrix"
    params = {"key": settings.graphhopper_api_key} if settings.graphhopper_api_key else {}
    body = {
        "points": [[lng, lat] for lat, lng in coords],
        "out_arrays": ["distances", "times"],
        "vehicle": "truck",
    }
    try:
        async with httpx.AsyncClient(timeout=settings.routing_timeout_seconds) as client:
            resp = await client.post(url, params=params, json=body)
            resp.raise_for_status()
            data = resp.json()
            dists_km = [[round((v or 0.0) / 1000.0, 2) for v in row] for row in data["distances"]]
            durs_min = [[round((v or 0.0) / 60000.0, 1) for v in row] for row in data["times"]]
            return dists_km, durs_min
    except Exception as exc:
        logger.warning("GraphHopper matrix fetch failed: %s", exc)
        return None


async def compute_distance_time_matrix(
    locations: list[dict[str, Any]],
    strategy: str = "best_road_accessibility",
    cache: Optional[RouteMatrixCache] = None,
    settings: Optional[Agent4Settings] = None,
) -> tuple[list[list[float]], list[list[float]], str]:
    """Compute road distance & driving-time matrices using OSRM/GraphHopper + Redis cache."""
    cfg = settings or get_agent4_settings()
    matrix_cache = cache or RouteMatrixCache(cfg)
    coords = [(float(loc["lat"]), float(loc["lng"])) for loc in locations]
    cache_key = RouteMatrixCache.build_key(coords, cfg.routing_provider, strategy)

    cached, freshness = matrix_cache.get_with_freshness(cache_key)
    if cached and freshness == "fresh":
        return cached["distance_matrix_km"], cached["duration_matrix_min"], "fresh"

    live_result = None
    if cfg.routing_provider == "graphhopper":
        live_result = await _fetch_graphhopper_matrix(coords, cfg)
    elif cfg.routing_provider == "osrm":
        live_result = await _fetch_osrm_matrix(coords, cfg)

    if live_result is not None:
        dist_mat, dur_mat = live_result
        matrix_cache.set(cache_key, {"distance_matrix_km": dist_mat, "duration_matrix_min": dur_mat})
        return dist_mat, dur_mat, "fresh"

    # If live routing failed/offline but we have stale Redis cache, return stale cache explicitly
    if cached and freshness == "stale":
        return cached["distance_matrix_km"], cached["duration_matrix_min"], "stale"

    # Deterministic offline fallback
    dist_mat, dur_mat = _offline_indian_road_matrix(locations, strategy=strategy)
    matrix_cache.set(cache_key, {"distance_matrix_km": dist_mat, "duration_matrix_min": dur_mat})
    return dist_mat, dur_mat, "offline_fallback"
