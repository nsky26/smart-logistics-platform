"""FastAPI endpoints for Agent 2: Shipment Consolidation Agent."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.agent2.graph import run_consolidation_pipeline
from app.agent2.models import ConsolidationGroup
from app.agent2.schemas import (
    Agent6HandoffPayload,
    ConsolidateRequest,
    GroupDetailResponse,
    RecheckRequest,
)
from app.database import get_db

router = APIRouter(prefix="/agent2", tags=["agent2"])


@router.post("/consolidate", response_model=Agent6HandoffPayload)
def trigger_consolidation(
    req: ConsolidateRequest,
    db: Session = Depends(get_db),
) -> Agent6HandoffPayload:
    """Trigger Agent 2 consolidation across validated, unassigned shipments."""
    return run_consolidation_pipeline(
        db=db,
        trigger=req.trigger,
        shipment_ids=req.shipment_ids,
        agent6_override=req.agent6_override,
        reference_time_iso=req.reference_time_iso,
    )


@router.post("/recheck", response_model=Agent6HandoffPayload)
def recheck_after_cancellation(
    req: RecheckRequest,
    db: Session = Depends(get_db),
) -> Agent6HandoffPayload:
    """Handle shipment cancellations and re-evaluate affected unassigned groups."""
    return run_consolidation_pipeline(
        db=db,
        trigger="cancellation",
        cancelled_shipment_ids=req.cancelled_shipment_ids,
        agent6_override=req.agent6_override,
        reference_time_iso=req.reference_time_iso,
    )


@router.get("/groups/{consolidation_id}", response_model=GroupDetailResponse)
def get_consolidation_group(
    consolidation_id: str,
    db: Session = Depends(get_db),
) -> GroupDetailResponse:
    """Fetch a persisted consolidation group and its assigned shipment IDs."""
    grp = db.get(ConsolidationGroup, consolidation_id)
    if not grp:
        raise HTTPException(
            status_code=404,
            detail=f"Consolidation group '{consolidation_id}' not found",
        )
    return GroupDetailResponse(
        consolidation_id=grp.consolidation_id,
        status=grp.status,  # type: ignore[arg-type]
        vehicle_tier=grp.vehicle_tier,
        vehicle_capacity_kg=grp.vehicle_capacity_kg,
        vehicle_capacity_cft=grp.vehicle_capacity_cft,
        total_weight_kg=grp.total_weight_kg,
        total_volume_cft=grp.total_volume_cft,
        weight_utilization_pct=grp.weight_utilization_pct,
        volume_utilization_pct=grp.volume_utilization_pct,
        corridor_label=grp.corridor_label,
        estimated_route_km=grp.estimated_route_km,
        detour_km=grp.detour_km,
        compatibility_score=grp.compatibility_score,
        estimated_separate_cost=grp.estimated_separate_cost,
        estimated_shared_cost=grp.estimated_shared_cost,
        estimated_savings=grp.estimated_savings,
        dispatch_recommendation=grp.dispatch_recommendation,  # type: ignore[arg-type]
        wait_until_iso=grp.wait_until_iso,
        earliest_pickup_iso=grp.earliest_pickup_iso,
        latest_delivery_iso=grp.latest_delivery_iso,
        loading_notes=list(grp.loading_notes or []),
        explanation=grp.explanation or "",
        shipment_ids=[
            m.shipment_id
            for m in sorted(grp.shipments, key=lambda x: x.sequence_order)
            if m.status == "assigned"
        ],
        created_at_iso=grp.created_at.isoformat() if grp.created_at else None,
        updated_at_iso=grp.updated_at.isoformat() if grp.updated_at else None,
    )
