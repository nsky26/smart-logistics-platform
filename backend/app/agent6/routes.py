"""FastAPI router for Agent 6: Logistics Coordinator Agent."""

from __future__ import annotations

import uuid
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.agent6.graph import run_coordination_pipeline, run_incident_pipeline
from app.agent6.models import CoordinationEventRecord, DispatchOrderRecord
from app.agent6.schemas import (
    CoordinationRequest,
    CoordinationResponse,
    IncidentCoordinationRequest,
    OperatorApprovalRequest,
)
from app.database import get_db

router = APIRouter(prefix="/agent6", tags=["Agent 6: Logistics Coordinator"])


@router.post("/coordinate", response_model=CoordinationResponse)
async def coordinate_dispatch(
    payload: CoordinationRequest,
    db: Session = Depends(get_db),
) -> CoordinationResponse:
    """Evaluate dispatch readiness from Agents 4 & 5 and grant/hold dispatch approval."""
    return await run_coordination_pipeline(payload, db=db)


@router.post("/approve/{dispatch_id}", response_model=CoordinationResponse)
def approve_dispatch(
    dispatch_id: str,
    payload: OperatorApprovalRequest,
    db: Session = Depends(get_db),
) -> CoordinationResponse:
    """Operator override/approval for held dispatches."""
    rec = db.get(DispatchOrderRecord, dispatch_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Dispatch '{dispatch_id}' not found.")

    if not rec.eway_bill_verified and not payload.eway_bill_number:
        raise HTTPException(
            status_code=422,
            detail="Cannot approve dispatch without eway_bill_number when e-Way bill is required.",
        )

    rec.status = "dispatched"
    rec.approved_by = payload.operator_id
    rec.local_road_confirmed = payload.local_road_confirmed
    if payload.eway_bill_number:
        rec.eway_bill_verified = True
    rec.summary = f"Dispatch approved and released by {payload.operator_id}: {payload.notes}"
    rec.events.append(
        CoordinationEventRecord(
            event_id=f"EVT_{uuid.uuid4().hex[:8].upper()}",
            dispatch_id=rec.dispatch_id,
            event_type="operator_approved",
            actor=payload.operator_id,
            details=payload.notes,
        )
    )
    db.commit()

    return CoordinationResponse(
        dispatch_id=rec.dispatch_id,
        reference_id=rec.reference_id,
        route_id=rec.route_id,
        cost_run_id=rec.cost_run_id,
        status="dispatched",
        transporter_id=rec.transporter_id,
        vehicle_id=rec.vehicle_id,
        total_landed_cost_inr=rec.total_landed_cost_inr,
        action_items=["Handed off to Agent 7 for live GPS tracking."],
        warnings=rec.warnings_json,
        summary=rec.summary,
        next_agent_trigger="agent7",
    )


@router.post("/incident", response_model=CoordinationResponse)
async def handle_incident(
    payload: IncidentCoordinationRequest,
    db: Session = Depends(get_db),
) -> CoordinationResponse:
    """Coordinate mid-transit incidents reported by Agent 7 or operators."""
    res = await run_incident_pipeline(payload, db=db)
    if res is None:
        raise HTTPException(status_code=404, detail=f"Dispatch '{payload.dispatch_id}' not found.")
    return res


@router.get("/dispatches/{dispatch_id}")
def get_dispatch(
    dispatch_id: str,
    db: Session = Depends(get_db),
) -> dict:
    rec = db.get(DispatchOrderRecord, dispatch_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Dispatch '{dispatch_id}' not found.")
    return {
        "dispatch_id": rec.dispatch_id,
        "reference_id": rec.reference_id,
        "route_id": rec.route_id,
        "status": rec.status,
        "approved_by": rec.approved_by,
        "total_landed_cost_inr": rec.total_landed_cost_inr,
        "summary": rec.summary,
        "events": [
            {
                "event_id": e.event_id,
                "event_type": e.event_type,
                "actor": e.actor,
                "details": e.details,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in rec.events
        ],
    }
