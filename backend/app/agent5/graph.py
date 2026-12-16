"""Async LangGraph orchestration for Agent 5: Cost & Delivery Optimisation Agent."""

from __future__ import annotations

import uuid
from functools import partial
from typing import Any, Optional, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from app.agent5.config import get_agent5_settings
from app.agent5.models import CostOptimizationRecord
from app.agent5.optimizer import rank_commercial_options
from app.agent5.schemas import (
    Agent6CostHandoff,
    CommercialStatus,
    CostOptimizationRequest,
    CostOptimizationResponse,
)


class Agent5State(TypedDict, total=False):
    run_id: str
    request_data: dict[str, Any]
    ranked_options: list[dict[str, Any]]
    selected_option: Optional[dict[str, Any]]
    status: CommercialStatus
    estimated_savings_inr: float
    warnings: list[str]
    explanation: str
    final_response: dict[str, Any]


async def _node_evaluate_and_rank(state: Agent5State) -> Agent5State:
    req = CostOptimizationRequest(**state["request_data"])
    settings = get_agent5_settings()
    ranked = rank_commercial_options(req, settings=settings)

    if not ranked:
        return {
            **state,
            "ranked_options": [],
            "selected_option": None,
            "status": "infeasible_no_options",
            "estimated_savings_inr": 0.0,
            "warnings": ["No valid transporter quote or route alternative combinations found."],
        }

    selected = ranked[0]
    status: CommercialStatus = "completed"
    warnings = list(selected.warnings)
    if req.target_budget_inr is not None and not selected.within_budget:
        status = "budget_exceeded_escalated"
        warnings.append(
            f"Best option (INR {selected.cost_breakdown.total_landed_cost_inr}) exceeds target budget "
            f"(INR {req.target_budget_inr}); escalating to Agent 6."
        )

    savings = 0.0
    if req.baseline_separate_cost_inr is not None:
        savings = round(req.baseline_separate_cost_inr - selected.cost_breakdown.total_landed_cost_inr, 2)

    return {
        **state,
        "ranked_options": [o.model_dump() for o in ranked],
        "selected_option": selected.model_dump(),
        "status": status,
        "estimated_savings_inr": savings,
        "warnings": list(dict.fromkeys(warnings)),
    }


async def _node_explain(state: Agent5State) -> Agent5State:
    sel = state.get("selected_option")
    if not sel:
        return {**state, "explanation": "No commercial option available."}

    cb = sel["cost_breakdown"]
    explanation = (
        f"Selected {sel['transporter_name'] or sel['transporter_id']} ({sel['vehicle_type']}) on "
        f"strategy '{sel['strategy']}': total landed cost INR {cb['total_landed_cost_inr']} "
        f"(base INR {cb['base_freight_inr']}, toll INR {cb['toll_estimate_inr']}, GST INR {cb['gst_inr']}), "
        f"ETA {sel['estimated_total_minutes']} min, composite score {sel['composite_score']}. "
        f"Estimated savings vs baseline: INR {state.get('estimated_savings_inr', 0.0)}."
    )
    return {**state, "explanation": explanation}


async def _node_persist_and_handoff(
    state: Agent5State,
    db: Optional[Session] = None,
) -> Agent5State:
    req = CostOptimizationRequest(**state["request_data"])
    run_id = state["run_id"]
    sel = state.get("selected_option")
    status = state["status"]

    handoff = Agent6CostHandoff(
        run_id=run_id,
        reference_id=req.reference_id,
        route_id=req.route_id,
        status=status,
        selected_option=sel,
        estimated_savings_vs_baseline_inr=state.get("estimated_savings_inr", 0.0),
        warnings=state.get("warnings", []),
        explanation=state.get("explanation", ""),
    ).model_dump()

    response_obj = CostOptimizationResponse(
        run_id=run_id,
        reference_id=req.reference_id,
        route_id=req.route_id,
        status=status,
        selected_option=sel,
        ranked_options=state.get("ranked_options", []),
        estimated_savings_vs_baseline_inr=state.get("estimated_savings_inr", 0.0),
        warnings=state.get("warnings", []),
        explanation=state.get("explanation", ""),
        agent6_handoff=handoff,
    ).model_dump()

    if db is not None:
        record = CostOptimizationRecord(
            run_id=run_id,
            reference_id=req.reference_id,
            route_id=req.route_id,
            status=status,
            selected_option_id=sel["option_id"] if sel else None,
            selected_strategy=sel["strategy"] if sel else None,
            selected_transporter_id=sel["transporter_id"] if sel else None,
            total_landed_cost_inr=sel["cost_breakdown"]["total_landed_cost_inr"] if sel else 0.0,
            estimated_savings_vs_baseline_inr=state.get("estimated_savings_inr", 0.0),
            ranked_options_json=state.get("ranked_options", []),
            warnings_json=state.get("warnings", []),
            explanation=state.get("explanation", ""),
            handoff_agent6_payload=handoff,
        )
        db.add(record)
        db.commit()

    return {**state, "final_response": response_obj}


def build_agent5_graph(db: Optional[Session] = None):
    graph = StateGraph(Agent5State)
    graph.add_node("evaluate_and_rank", _node_evaluate_and_rank)
    graph.add_node("explain", _node_explain)
    graph.add_node("persist_and_handoff", partial(_node_persist_and_handoff, db=db))

    graph.add_edge(START, "evaluate_and_rank")
    graph.add_edge("evaluate_and_rank", "explain")
    graph.add_edge("explain", "persist_and_handoff")
    graph.add_edge("persist_and_handoff", END)
    return graph.compile()


async def run_cost_optimization_pipeline(
    request: CostOptimizationRequest,
    db: Optional[Session] = None,
) -> CostOptimizationResponse:
    compiled = build_agent5_graph(db=db)
    initial_state: Agent5State = {
        "run_id": f"COST_{uuid.uuid4().hex[:10].upper()}",
        "request_data": request.model_dump(),
    }
    final_state = await compiled.ainvoke(initial_state)
    return CostOptimizationResponse(**final_state["final_response"])
