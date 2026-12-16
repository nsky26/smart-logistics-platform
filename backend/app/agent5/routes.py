"""FastAPI router for Agent 5: Cost & Delivery Optimisation Agent."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.agent5.graph import run_cost_optimization_pipeline
from app.agent5.models import CostOptimizationRecord
from app.agent5.schemas import CostOptimizationRequest, CostOptimizationResponse
from app.database import get_db

router = APIRouter(prefix="/agent5", tags=["Agent 5: Cost & Delivery Optimisation"])


@router.post("/optimize", response_model=CostOptimizationResponse)
async def optimize_commercial_cost(
    payload: CostOptimizationRequest,
    db: Session = Depends(get_db),
) -> CostOptimizationResponse:
    """Rank transporter quotes + route alternatives by total landed cost, SLA, and safety."""
    return await run_cost_optimization_pipeline(payload, db=db)


@router.get("/runs/{run_id}")
def get_cost_optimization_run(
    run_id: str,
    db: Session = Depends(get_db),
) -> dict:
    """Retrieve a persisted Agent 5 cost optimization run."""
    rec = db.get(CostOptimizationRecord, run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Cost optimization run '{run_id}' not found.")
    return {
        "run_id": rec.run_id,
        "reference_id": rec.reference_id,
        "route_id": rec.route_id,
        "status": rec.status,
        "selected_option_id": rec.selected_option_id,
        "selected_transporter_id": rec.selected_transporter_id,
        "total_landed_cost_inr": rec.total_landed_cost_inr,
        "estimated_savings_vs_baseline_inr": rec.estimated_savings_vs_baseline_inr,
        "ranked_options": rec.ranked_options_json,
        "warnings": rec.warnings_json,
        "explanation": rec.explanation,
        "handoff_agent6_payload": rec.handoff_agent6_payload,
    }
