"""Async LangGraph StateGraph orchestration for Agent 4: Route Optimisation Agent."""

from __future__ import annotations

import uuid
from functools import partial
from typing import Optional

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from app.agent4.nodes import (
    node1_location_processing,
    node2_distance_matrix,
    node3_road_compliance,
    node4_vrp_optimization,
    node5_operational_fuel_toll_estimator,
    node6_dynamic_exception_handler,
    node7_llm_explainer,
    node8_persist_and_handoff,
)
from app.agent4.routing_engine import RouteMatrixCache
from app.agent4.schemas import (
    DynamicReoptimizeRequest,
    ExceptionRequest,
    RouteOptimizationRequest,
    RouteOptimizationResponse,
)
from app.agent4.state import Agent4State


def _route_after_node1(state: Agent4State) -> str:
    if state.get("halted_for_disambiguation"):
        return "node7"
    return "node2"


def _route_after_node4(state: Agent4State) -> str:
    if state.get("is_infeasible"):
        return "node7"
    return "node5"


def build_agent4_graph(
    db: Optional[Session] = None,
    matrix_cache: Optional[RouteMatrixCache] = None,
):
    """Build and compile the 8-node async LangGraph workflow for Agent 4."""
    graph = StateGraph(Agent4State)

    graph.add_node("node1", node1_location_processing)
    graph.add_node("node2", partial(node2_distance_matrix, cache=matrix_cache))
    graph.add_node("node3", node3_road_compliance)
    graph.add_node("node4", node4_vrp_optimization)
    graph.add_node("node5", node5_operational_fuel_toll_estimator)
    graph.add_node("node6", node6_dynamic_exception_handler)
    graph.add_node("node7", node7_llm_explainer)
    graph.add_node("node8", partial(node8_persist_and_handoff, db=db))

    graph.add_edge(START, "node1")
    graph.add_conditional_edges("node1", _route_after_node1, {"node2": "node2", "node7": "node7"})
    graph.add_edge("node2", "node3")
    graph.add_edge("node3", "node4")
    graph.add_conditional_edges("node4", _route_after_node4, {"node5": "node5", "node7": "node7"})
    graph.add_edge("node5", "node6")
    graph.add_edge("node6", "node7")
    graph.add_edge("node7", "node8")
    graph.add_edge("node8", END)

    return graph.compile()


async def run_optimization_pipeline(
    request: RouteOptimizationRequest,
    db: Optional[Session] = None,
    matrix_cache: Optional[RouteMatrixCache] = None,
) -> RouteOptimizationResponse:
    compiled = build_agent4_graph(db=db, matrix_cache=matrix_cache)
    initial_state: Agent4State = {
        "mode": "optimize",
        "route_id": f"RTE_{uuid.uuid4().hex[:10].upper()}",
        "reference_id": request.reference_id,
        "request_data": request.model_dump(),
        "warnings": [],
    }
    final_state = await compiled.ainvoke(initial_state)
    return RouteOptimizationResponse(**final_state["final_response"])


async def run_reoptimization_pipeline(
    reopt: DynamicReoptimizeRequest,
    db: Optional[Session] = None,
    matrix_cache: Optional[RouteMatrixCache] = None,
) -> RouteOptimizationResponse:
    """Apply cancellations, additions, road closures, or deadline changes and re-run LangGraph."""
    base_req = reopt.original_request.model_copy(deep=True)
    cancelled = set(reopt.cancelled_shipment_ids)
    filtered_shipments = [s for s in base_req.shipments if s.shipment_id not in cancelled]
    filtered_shipments.extend(reopt.added_shipments)

    for s in filtered_shipments:
        if s.shipment_id in reopt.updated_deadlines:
            s.latest_delivery_iso = reopt.updated_deadlines[s.shipment_id]

    base_req.shipments = filtered_shipments
    if not filtered_shipments:
        from app.agent4.schemas import Agent5HandoffPayload, Agent6HandoffPayload

        msg = f"All shipments cancelled on route {reopt.route_id}; route marked cancelled."
        a5 = Agent5HandoffPayload(
            route_id=reopt.route_id,
            reference_id=base_req.reference_id,
            status="cancelled",
            ranked_alternatives=[],
        )
        a6 = Agent6HandoffPayload(
            route_id=reopt.route_id,
            reference_id=base_req.reference_id,
            status="cancelled",
            warnings=[msg],
            explanation=msg,
        )
        return RouteOptimizationResponse(
            route_id=reopt.route_id,
            reference_id=base_req.reference_id,
            status="cancelled",
            warnings=[msg],
            explanation=msg,
            agent5_handoff=a5,
            agent6_handoff=a6,
        )

    base_req.departure_time_iso = reopt.current_time_iso
    base_req.active_road_closures = list(
        dict.fromkeys(base_req.active_road_closures + reopt.closed_location_ids)
    )

    compiled = build_agent4_graph(db=db, matrix_cache=matrix_cache)
    initial_state: Agent4State = {
        "mode": "reoptimize",
        "route_id": reopt.route_id,
        "reference_id": base_req.reference_id,
        "request_data": base_req.model_dump(),
        "reoptimize_data": reopt.model_dump(),
        "warnings": [f"Re-optimized due to {reopt.trigger_type}: {reopt.reason}"],
    }
    final_state = await compiled.ainvoke(initial_state)
    return RouteOptimizationResponse(**final_state["final_response"])


async def run_exception_pipeline(
    exc_req: ExceptionRequest,
    db: Optional[Session] = None,
    matrix_cache: Optional[RouteMatrixCache] = None,
) -> RouteOptimizationResponse:
    """Handle GPS signal loss (retaining stale state) or vehicle breakdown/emergency diversion."""
    compiled = build_agent4_graph(db=db, matrix_cache=matrix_cache)
    initial_state: Agent4State = {
        "mode": "exception",
        "route_id": exc_req.route_id,
        "reference_id": exc_req.original_request.reference_id,
        "request_data": exc_req.original_request.model_dump(),
        "exception_data": exc_req.model_dump(),
        "warnings": [f"Exception ({exc_req.exception_type}): {exc_req.reason}"],
    }
    final_state = await compiled.ainvoke(initial_state)
    return RouteOptimizationResponse(**final_state["final_response"])
