"""LangGraph state definition for Agent 4: Route Optimisation Agent."""

from __future__ import annotations

from typing import Any, Optional, TypedDict


class Agent4State(TypedDict, total=False):
    # Execution mode
    mode: str  # "optimize" | "reoptimize" | "exception"
    route_id: str
    reference_id: str

    # Raw inputs
    request_data: dict[str, Any]
    reoptimize_data: Optional[dict[str, Any]]
    exception_data: Optional[dict[str, Any]]

    # Node 1: Location Processing & Disambiguation
    resolved_locations: dict[str, dict[str, Any]]
    disambiguation_requests: list[dict[str, Any]]
    halted_for_disambiguation: bool

    # Node 2: Distance Matrix & Alternative Route Generation
    distance_matrix_km: list[list[float]]
    duration_matrix_min: list[list[float]]
    matrix_node_ids: list[str]
    data_freshness: str  # "fresh" | "stale" | "offline_fallback"
    candidate_strategies: list[str]

    # Node 3: Indian Road, Seasonal & Compliance Evaluator
    compliance_findings: list[dict[str, Any]]
    requires_local_confirmation: bool
    blocked_location_ids: list[str]
    transfer_hub_recommended: Optional[dict[str, Any]]

    # Node 4: Multi-Stop VRP / CVRP / VRPTW Optimization
    vrp_solutions: list[dict[str, Any]]
    infeasibility_report: Optional[dict[str, Any]]
    is_infeasible: bool

    # Node 5: Operational Time, Fuel & Toll Estimator
    enriched_alternatives: list[dict[str, Any]]
    recommended_alternative: Optional[dict[str, Any]]

    # Node 6: Dynamic Re-Optimization & Exception Handler
    location_status: str  # "live" | "stale" | "unknown"
    last_known_location: Optional[dict[str, Any]]
    replacement_vehicle_request: Optional[dict[str, Any]]
    revision_record: Optional[dict[str, Any]]

    # Node 7: LLM Trade-Off & Uncertainty Explainer
    explanation: str

    # Node 8: Persist & Handoff
    status: str
    warnings: list[str]
    agent5_handoff: dict[str, Any]
    agent6_handoff: dict[str, Any]
    final_response: dict[str, Any]
