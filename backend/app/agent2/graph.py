"""LangGraph StateGraph wiring all 7 nodes of Agent 2: Shipment Consolidation Agent."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from app.agent2.config import Agent2Settings, get_agent2_settings
from app.agent2.nodes import Agent2Nodes
from app.agent2.schemas import Agent6HandoffPayload, TriggerType
from app.agent2.state import Agent2State


def build_agent2_graph(db: Session, settings: Agent2Settings | None = None):
    """Compile the 7-node LangGraph state graph for Agent 2."""
    nodes = Agent2Nodes(db=db, settings=settings)

    builder = StateGraph(Agent2State)
    builder.add_node("fetch_pending_shipments", nodes.fetch_pending_shipments)
    builder.add_node("spatial_time_clustering", nodes.spatial_time_clustering)
    builder.add_node("cargo_safety_evaluator", nodes.cargo_safety_evaluator)
    builder.add_node("capacity_load_optimizer", nodes.capacity_load_optimizer)
    builder.add_node("cost_wait_evaluator", nodes.cost_wait_evaluator)
    builder.add_node("proposal_explanation_generator", nodes.proposal_explanation_generator)
    builder.add_node("persist_and_handoff", nodes.persist_and_handoff)

    builder.add_edge(START, "fetch_pending_shipments")
    builder.add_edge("fetch_pending_shipments", "spatial_time_clustering")
    builder.add_edge("spatial_time_clustering", "cargo_safety_evaluator")
    builder.add_edge("cargo_safety_evaluator", "capacity_load_optimizer")
    builder.add_edge("capacity_load_optimizer", "cost_wait_evaluator")
    builder.add_edge("cost_wait_evaluator", "proposal_explanation_generator")
    builder.add_edge("proposal_explanation_generator", "persist_and_handoff")
    builder.add_edge("persist_and_handoff", END)

    return builder.compile()


def run_consolidation_pipeline(
    db: Session,
    trigger: TriggerType = "scheduled_batch",
    shipment_ids: Optional[list[str]] = None,
    cancelled_shipment_ids: Optional[list[str]] = None,
    agent6_override: bool = False,
    reference_time_iso: Optional[str] = None,
    settings: Agent2Settings | None = None,
) -> Agent6HandoffPayload:
    """Execute the full 7-node Agent 2 pipeline and return the Agent 6 handoff payload."""
    cfg = settings or get_agent2_settings()
    graph = build_agent2_graph(db=db, settings=cfg)

    initial_state: Agent2State = {
        "run_id": f"RUN_{uuid.uuid4().hex[:8].upper()}",
        "trigger": trigger,
        "reference_time_iso": reference_time_iso or datetime.now(timezone.utc).isoformat(),
        "requested_shipment_ids": shipment_ids,
        "cancelled_shipment_ids": cancelled_shipment_ids or [],
        "agent6_override": agent6_override,
        "errors": [],
    }
    final_state = graph.invoke(initial_state)
    return Agent6HandoffPayload(**final_state["handoff_payload"])
