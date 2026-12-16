"""LangGraph TypedDict state for Agent 3: Transporter Discovery Agent."""

from __future__ import annotations

from typing import Any, TypedDict


class Agent3State(TypedDict, total=False):
    run_id: str
    request: dict[str, Any]
    reference_time_iso: str

    # Node 1: Multi-source & multi-level geo discovery
    geo_search_level: str
    ambiguous_locations: list[str]
    is_multi_leg: bool
    route_legs: list[dict[str, Any]]
    discovered_candidates: list[dict[str, Any]]  # candidate transporter+vehicle+docs+metrics dicts
    peak_season_adjustments: list[str]

    # Node 2: Stage 1 hard-constraint filtering
    passed_candidates: list[dict[str, Any]]
    rejected_candidates: list[dict[str, Any]]
    stage1_escalation_reasons: list[str]

    # Node 3: Async outreach & quote collection
    outreach_records: list[dict[str, Any]]
    raw_inbound_quotes: list[dict[str, Any]]

    # Node 4: LLM Prompt 1 (Regional-language/voice quote parser)
    parsed_quotes: list[dict[str, Any]]
    clarification_messages: list[dict[str, Any]]

    # Node 5: Cost normalization & anomaly/fraud detection
    normalized_quotes: list[dict[str, Any]]
    anomaly_escalation_reasons: list[str]

    # Node 6: Stage 2 reliability scoring & ranking
    shortlists_by_leg: list[dict[str, Any]]
    no_verified_available: bool

    # Node 7: LLM Prompt 2 (Explainable recommendation & escalation writer)
    escalation_ticket: dict[str, Any]

    # Node 8: Persist & handoff to Agent 6
    handoff_payload: dict[str, Any]
    audit_log: list[str]
    errors: list[str]
