"""Async LangGraph StateGraph wiring all 8 nodes of Agent 3: Transporter Discovery Agent."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from app.agent3.cache import IdempotencyAndQuoteCache
from app.agent3.config import Agent3Settings, get_agent3_settings
from app.agent3.models import Quotation, ReliabilityMetric
from app.agent3.nodes import Agent3Nodes
from app.agent3.schemas import Agent6DiscoveryHandoff, CancelAndReplaceRequest, DiscoveryRequest
from app.agent3.state import Agent3State


def build_agent3_graph(
    db: Session,
    settings: Agent3Settings | None = None,
    cache: IdempotencyAndQuoteCache | None = None,
):
    """Compile the 8-node async LangGraph state graph for Agent 3."""
    nodes = Agent3Nodes(db=db, settings=settings, cache=cache)

    builder = StateGraph(Agent3State)
    builder.add_node("geo_discovery", nodes.node1_geo_discovery)
    builder.add_node("stage1_filter", nodes.node2_stage1_filter)
    builder.add_node("async_outreach", nodes.node3_async_outreach)
    builder.add_node("parse_quotes", nodes.node4_parse_quotes)
    builder.add_node("cost_and_anomaly", nodes.node5_cost_and_anomaly)
    builder.add_node("stage2_ranking", nodes.node6_stage2_ranking)
    builder.add_node("explain_and_escalate", nodes.node7_explain_and_escalate)
    builder.add_node("persist_and_handoff", nodes.node8_persist_and_handoff)

    builder.add_edge(START, "geo_discovery")
    builder.add_edge("geo_discovery", "stage1_filter")
    builder.add_edge("stage1_filter", "async_outreach")
    builder.add_edge("async_outreach", "parse_quotes")
    builder.add_edge("parse_quotes", "cost_and_anomaly")
    builder.add_edge("cost_and_anomaly", "stage2_ranking")
    builder.add_edge("stage2_ranking", "explain_and_escalate")
    builder.add_edge("explain_and_escalate", "persist_and_handoff")
    builder.add_edge("persist_and_handoff", END)

    return builder.compile()


async def run_discovery_pipeline(
    db: Session,
    request: DiscoveryRequest,
    settings: Agent3Settings | None = None,
    cache: IdempotencyAndQuoteCache | None = None,
) -> Agent6DiscoveryHandoff:
    """Execute the full 8-node async Agent 3 pipeline."""
    cfg = settings or get_agent3_settings()
    graph = build_agent3_graph(db=db, settings=cfg, cache=cache)

    initial_state: Agent3State = {
        "run_id": f"DISC_{uuid.uuid4().hex[:8].upper()}",
        "request": request.model_dump(),
        "reference_time_iso": request.reference_time_iso or datetime.now(timezone.utc).isoformat(),
        "audit_log": [],
        "errors": [],
    }
    final_state = await graph.ainvoke(initial_state)
    return Agent6DiscoveryHandoff(**final_state["handoff_payload"])


async def cancel_and_replace_transporter(
    db: Session,
    payload: CancelAndReplaceRequest,
    settings: Agent3Settings | None = None,
) -> Agent6DiscoveryHandoff:
    """Mark cancelled quote, penalize reliability, and auto-trigger replacement discovery."""
    quotes = (
        db.query(Quotation)
        .filter(
            Quotation.discovery_run_id == payload.discovery_run_id,
            Quotation.transporter_id == payload.cancelled_transporter_id,
        )
        .all()
    )
    for q in quotes:
        q.status = "cancelled"

    rel = db.get(ReliabilityMetric, payload.cancelled_transporter_id)
    if rel:
        rel.cancelled_trips += 1
        total = rel.completed_trips + rel.cancelled_trips
        rel.cancellation_rate = round(rel.cancelled_trips / total, 4) if total > 0 else 1.0
        rel.completion_rate = round(rel.completed_trips / total, 4) if total > 0 else 0.0
        rel.last_cancellation_reason = payload.cancellation_reason
        if total >= (settings or get_agent3_settings()).min_trips_for_history:
            rel.history_status = "established"
    db.commit()

    replacement_req = payload.original_request.model_copy(deep=True)
    replacement_req.request_type = "cancellation_replacement"
    if payload.cancelled_transporter_id not in replacement_req.excluded_transporter_ids:
        replacement_req.excluded_transporter_ids.append(payload.cancelled_transporter_id)

    return await run_discovery_pipeline(db=db, request=replacement_req, settings=settings)
