"""Async LangGraph orchestration for Agent 6: Logistics Coordinator Agent."""

from __future__ import annotations

import uuid
from functools import partial
from typing import Any, Optional, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from app.agent6.models import CoordinationEventRecord, DispatchOrderRecord
from app.agent6.schemas import (
    CoordinationRequest,
    CoordinationResponse,
    DispatchStatus,
    IncidentCoordinationRequest,
)


EWAY_BILL_THRESHOLD_INR = 50000.0


class Agent6State(TypedDict, total=False):
    dispatch_id: str
    request_data: dict[str, Any]
    status: DispatchStatus
    route_id: Optional[str]
    cost_run_id: Optional[str]
    transporter_id: Optional[str]
    vehicle_id: Optional[str]
    total_landed_cost_inr: float
    action_items: list[str]
    warnings: list[str]
    summary: str
    next_agent_trigger: Optional[str]
    final_response: dict[str, Any]


async def _node_check_readiness(state: Agent6State) -> Agent6State:
    req = CoordinationRequest(**state["request_data"])
    a4 = req.agent4_handoff
    a5 = req.agent5_handoff

    action_items: list[str] = []
    warnings: list[str] = []
    route_id = a4.route_id if a4 else (a5.route_id if a5 else None)
    cost_run_id = a5.run_id if a5 else None
    transporter_id = a5.selected_option.transporter_id if (a5 and a5.selected_option) else None
    vehicle_id = a5.selected_option.vehicle_id if (a5 and a5.selected_option) else None
    total_cost = a5.selected_option.cost_breakdown.total_landed_cost_inr if (a5 and a5.selected_option) else 0.0

    if a4:
        warnings.extend(a4.warnings)
    if a5:
        warnings.extend(a5.warnings)

    # 0. Guard against empty dispatch (no route and no transporter)
    if route_id is None and transporter_id is None:
        return {
            **state,
            "route_id": None,
            "cost_run_id": None,
            "transporter_id": None,
            "vehicle_id": None,
            "total_landed_cost_inr": 0.0,
            "status": "escalated_to_operator",
            "action_items": ["Provide validated Agent 4 route and Agent 5 commercial selection before dispatch."],
            "warnings": ["Cannot approve dispatch without route_id and transporter_id."],
            "next_agent_trigger": None,
            "summary": f"Dispatch {req.reference_id} escalated: missing route and transporter assignment.",
        }

    # 1. Check hard blockers from Agent 4 (disambiguation / infeasibility / breakdown)
    if a4 and a4.status in ("disambiguation_required", "infeasible", "diverted_breakdown"):
        if a4.disambiguation_requests:
            action_items.append("Resolve ambiguous village/GPS pin before dispatch.")
        if a4.infeasibility and a4.infeasibility.is_infeasible:
            action_items.append(f"Route infeasible: {a4.infeasibility.exact_reason}")
        if a4.replacement_vehicle_request:
            action_items.append("Dispatch replacement vehicle request to Agent 3.")
        return {
            **state,
            "route_id": route_id,
            "cost_run_id": cost_run_id,
            "transporter_id": transporter_id,
            "vehicle_id": vehicle_id,
            "total_landed_cost_inr": total_cost,
            "status": "escalated_to_operator",
            "action_items": action_items,
            "warnings": list(dict.fromkeys(warnings)),
            "next_agent_trigger": "agent3" if (a4.replacement_vehicle_request is not None) else None,
            "summary": f"Dispatch {req.reference_id} escalated to operator due to Agent 4 status '{a4.status}'.",
        }

    # 2. Check local road confirmation
    needs_local_conf = bool(
        a4 and a4.recommended_route and a4.recommended_route.requires_local_confirmation
    )
    if needs_local_conf and not req.local_road_confirmed:
        action_items.append("Confirm rural/unpaved road passability with local transporter/field agent.")
        return {
            **state,
            "route_id": route_id,
            "cost_run_id": cost_run_id,
            "transporter_id": transporter_id,
            "vehicle_id": vehicle_id,
            "total_landed_cost_inr": total_cost,
            "status": "hold_for_local_confirmation",
            "action_items": action_items,
            "warnings": list(dict.fromkeys(warnings)),
            "next_agent_trigger": None,
            "summary": "Dispatch held pending local road passability confirmation.",
        }

    # 3. Check e-Way bill compliance for cargo >= INR 50,000
    if req.cargo_value_inr >= EWAY_BILL_THRESHOLD_INR and not req.eway_bill_number:
        action_items.append(f"Generate/attach e-Way bill (cargo value INR {req.cargo_value_inr} >= 50,000).")
        return {
            **state,
            "route_id": route_id,
            "cost_run_id": cost_run_id,
            "transporter_id": transporter_id,
            "vehicle_id": vehicle_id,
            "total_landed_cost_inr": total_cost,
            "status": "hold_for_eway_bill",
            "action_items": action_items,
            "warnings": list(dict.fromkeys(warnings)),
            "next_agent_trigger": None,
            "summary": "Dispatch held pending mandatory e-Way bill.",
        }

    # 4. Check budget escalation from Agent 5
    if a5 and a5.status == "budget_exceeded_escalated" and not req.budget_override_approved:
        action_items.append("Approve budget override for selected transporter quote.")
        return {
            **state,
            "route_id": route_id,
            "cost_run_id": cost_run_id,
            "transporter_id": transporter_id,
            "vehicle_id": vehicle_id,
            "total_landed_cost_inr": total_cost,
            "status": "hold_for_budget_approval",
            "action_items": action_items,
            "warnings": list(dict.fromkeys(warnings)),
            "next_agent_trigger": None,
            "summary": "Dispatch held pending operator budget override approval.",
        }

    # 5. Approved / Dispatched -> hand off to Agent 7 (Live Vehicle Tracking)
    final_status: DispatchStatus = "dispatched" if req.auto_dispatch else "approved_for_dispatch"
    return {
        **state,
        "route_id": route_id,
        "cost_run_id": cost_run_id,
        "transporter_id": transporter_id,
        "vehicle_id": vehicle_id,
        "total_landed_cost_inr": total_cost,
        "status": final_status,
        "action_items": ["Handed off to Agent 7 for live GPS tracking & milestone monitoring."],
        "warnings": list(dict.fromkeys(warnings)),
        "next_agent_trigger": "agent7",
        "summary": (
            f"Dispatch {final_status} for {req.reference_id} (route {route_id}, "
            f"landed cost INR {total_cost})."
        ),
    }


async def _node_persist_dispatch(
    state: Agent6State,
    db: Optional[Session] = None,
) -> Agent6State:
    req = CoordinationRequest(**state["request_data"])
    dispatch_id = state["dispatch_id"]

    resp = CoordinationResponse(
        dispatch_id=dispatch_id,
        reference_id=req.reference_id,
        route_id=state.get("route_id"),
        cost_run_id=state.get("cost_run_id"),
        status=state["status"],
        transporter_id=state.get("transporter_id"),
        vehicle_id=state.get("vehicle_id"),
        total_landed_cost_inr=state.get("total_landed_cost_inr", 0.0),
        action_items=state.get("action_items", []),
        warnings=state.get("warnings", []),
        summary=state.get("summary", ""),
        next_agent_trigger=state.get("next_agent_trigger"),  # type: ignore[arg-type]
    ).model_dump()

    if db is not None:
        rec = DispatchOrderRecord(
            dispatch_id=dispatch_id,
            reference_id=req.reference_id,
            route_id=state.get("route_id"),
            cost_run_id=state.get("cost_run_id"),
            transporter_id=state.get("transporter_id"),
            vehicle_id=state.get("vehicle_id"),
            status=state["status"],
            approved_by=req.operator_id or ("auto_coordinator" if state["status"] in ("dispatched", "approved_for_dispatch") else None),
            eway_bill_verified=bool(req.eway_bill_number or req.cargo_value_inr < EWAY_BILL_THRESHOLD_INR),
            local_road_confirmed=req.local_road_confirmed,
            total_landed_cost_inr=state.get("total_landed_cost_inr", 0.0),
            action_items_json=state.get("action_items", []),
            warnings_json=state.get("warnings", []),
            summary=state.get("summary", ""),
        )
        rec.events.append(
            CoordinationEventRecord(
                event_id=f"EVT_{uuid.uuid4().hex[:8].upper()}",
                dispatch_id=dispatch_id,
                event_type="coordination_evaluated",
                actor=req.operator_id or "agent6",
                details=state.get("summary", ""),
                payload_json={"status": state["status"]},
            )
        )
        db.add(rec)
        db.commit()

    return {**state, "final_response": resp}


def build_agent6_graph(db: Optional[Session] = None):
    graph = StateGraph(Agent6State)
    graph.add_node("check_readiness", _node_check_readiness)
    graph.add_node("persist_dispatch", partial(_node_persist_dispatch, db=db))
    graph.add_edge(START, "check_readiness")
    graph.add_edge("check_readiness", "persist_dispatch")
    graph.add_edge("persist_dispatch", END)
    return graph.compile()


async def run_coordination_pipeline(
    request: CoordinationRequest,
    db: Optional[Session] = None,
) -> CoordinationResponse:
    compiled = build_agent6_graph(db=db)
    initial_state: Agent6State = {
        "dispatch_id": f"DSP_{uuid.uuid4().hex[:10].upper()}",
        "request_data": request.model_dump(),
    }
    final_state = await compiled.ainvoke(initial_state)
    return CoordinationResponse(**final_state["final_response"])


async def run_incident_pipeline(
    incident: IncidentCoordinationRequest,
    db: Optional[Session] = None,
) -> CoordinationResponse:
    """Coordinate mid-transit incidents reported by Agent 7 or field operators."""
    next_trigger: Optional[str] = "agent4"
    if incident.incident_type in ("vehicle_breakdown", "transporter_cancellation"):
        next_trigger = "agent3"

    action_items = [
        f"Incident '{incident.incident_type}' reported by {incident.reported_by}: {incident.reason}",
        f"Triggering {next_trigger} for recovery action.",
    ]
    summary = f"Dispatch {incident.dispatch_id} placed in incident_re_routing; coordinating {next_trigger}."

    if db is not None:
        rec = db.get(DispatchOrderRecord, incident.dispatch_id)
        if rec is None:
            return None
        rec.status = "incident_re_routing"
        rec.summary = summary
        rec.events.append(
            CoordinationEventRecord(
                event_id=f"EVT_{uuid.uuid4().hex[:8].upper()}",
                dispatch_id=rec.dispatch_id,
                event_type=incident.incident_type,
                actor=incident.reported_by,
                details=incident.reason,
                payload_json={"lat": incident.current_lat, "lng": incident.current_lng},
            )
        )
        db.commit()
        return CoordinationResponse(
            dispatch_id=rec.dispatch_id,
            reference_id=rec.reference_id,
            route_id=rec.route_id,
            cost_run_id=rec.cost_run_id,
            status="incident_re_routing",
            transporter_id=rec.transporter_id,
            vehicle_id=rec.vehicle_id,
            total_landed_cost_inr=rec.total_landed_cost_inr,
            action_items=action_items,
            warnings=[incident.reason],
            summary=summary,
            next_agent_trigger=next_trigger,  # type: ignore[arg-type]
        )

    return CoordinationResponse(
        dispatch_id=incident.dispatch_id,
        reference_id="UNKNOWN",
        status="incident_re_routing",
        action_items=action_items,
        warnings=[incident.reason],
        summary=summary,
        next_agent_trigger=next_trigger,  # type: ignore[arg-type]
    )
