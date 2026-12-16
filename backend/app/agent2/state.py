"""LangGraph state definition for Agent 2."""

from __future__ import annotations

from typing import Any, Optional, TypedDict


class Agent2State(TypedDict, total=False):
    run_id: str
    trigger: str
    reference_time_iso: str
    requested_shipment_ids: Optional[list[str]]
    cancelled_shipment_ids: list[str]
    agent6_override: bool

    # Node 1 outputs
    pending_shipments: list[dict[str, Any]]
    affected_group_ids: list[str]
    preserved_locked_group_ids: list[str]

    # Node 2 outputs
    candidate_clusters: list[dict[str, Any]]
    unclustered_shipment_ids: list[str]

    # Node 3 outputs (LLM Prompt 1)
    safety_by_cluster: dict[str, dict[str, Any]]
    incompatible_pairs: list[dict[str, str]]

    # Node 4 outputs (OR-Tools)
    packed_groups: list[dict[str, Any]]
    ungrouped_shipments: list[dict[str, Any]]

    # Node 5 outputs (Cost & Wait-Time)
    dissolved_group_ids: list[str]

    # Node 6 outputs (LLM Prompt 2)
    explanations: dict[str, Any]

    # Node 7 outputs (Persisted & Handoff)
    handoff_payload: dict[str, Any]
    errors: list[str]
