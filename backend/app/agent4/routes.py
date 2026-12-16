"""FastAPI router for Agent 4: Route Optimisation Agent."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.agent4.graph import (
    run_exception_pipeline,
    run_optimization_pipeline,
    run_reoptimization_pipeline,
)
from app.agent4.models import RouteRecord
from app.agent4.schemas import (
    DynamicReoptimizeRequest,
    ExceptionRequest,
    RouteHistoryResponse,
    RouteOptimizationRequest,
    RouteOptimizationResponse,
)
from app.database import get_db

router = APIRouter(prefix="/agent4", tags=["Agent 4: Route Optimisation"])


@router.post("/optimize", response_model=RouteOptimizationResponse)
async def optimize_route(
    payload: RouteOptimizationRequest,
    db: Session = Depends(get_db),
) -> RouteOptimizationResponse:
    """Compute ranked route alternatives, ETAs, fuel/toll estimates, and handoffs for Agents 5 & 6."""
    return await run_optimization_pipeline(payload, db=db)


@router.post("/reoptimize", response_model=RouteOptimizationResponse)
async def reoptimize_route(
    payload: DynamicReoptimizeRequest,
    db: Session = Depends(get_db),
) -> RouteOptimizationResponse:
    """Dynamically re-optimize a route on closures, traffic, cancellations, additions, or deadline changes."""
    return await run_reoptimization_pipeline(payload, db=db)


@router.post("/exception", response_model=RouteOptimizationResponse)
async def handle_route_exception(
    payload: ExceptionRequest,
    db: Session = Depends(get_db),
) -> RouteOptimizationResponse:
    """Handle GPS signal loss (stale state retention) or vehicle breakdown/emergency diversion."""
    return await run_exception_pipeline(payload, db=db)


@router.get("/routes/{route_id}/history", response_model=RouteHistoryResponse)
def get_route_history(
    route_id: str,
    db: Session = Depends(get_db),
) -> RouteHistoryResponse:
    """Retrieve stored route revisions and estimated vs actual history from PostgreSQL."""
    record = db.get(RouteRecord, route_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Route '{route_id}' not found.")

    revisions = [
        {
            "revision_id": r.revision_id,
            "revision_number": r.revision_number,
            "trigger_type": r.trigger_type,
            "revision_reason": r.revision_reason,
            "previous_distance_km": r.previous_distance_km,
            "revised_distance_km": r.revised_distance_km,
            "previous_eta_minutes": r.previous_eta_minutes,
            "revised_eta_minutes": r.revised_eta_minutes,
            "location_status": r.location_status,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in record.revisions
    ]
    history_events = [
        {
            "history_id": h.history_id,
            "event_type": h.event_type,
            "estimated_distance_km": h.estimated_distance_km,
            "actual_distance_km": h.actual_distance_km,
            "estimated_duration_minutes": h.estimated_duration_minutes,
            "actual_duration_minutes": h.actual_duration_minutes,
            "deviation_minutes": h.deviation_minutes,
            "notes": h.notes,
            "recorded_at": h.recorded_at.isoformat() if h.recorded_at else None,
        }
        for h in record.history_entries
    ]
    last_known = (
        {"lat": record.last_known_lat, "lng": record.last_known_lng}
        if record.last_known_lat is not None and record.last_known_lng is not None
        else None
    )

    return RouteHistoryResponse(
        route_id=record.route_id,
        reference_id=record.reference_id,
        status=record.status,  # type: ignore[arg-type]
        current_distance_km=record.total_distance_km,
        estimated_total_minutes=record.estimated_total_minutes,
        location_status=record.location_status,  # type: ignore[arg-type]
        last_known_location=last_known,
        revisions=revisions,
        history_events=history_events,
    )
