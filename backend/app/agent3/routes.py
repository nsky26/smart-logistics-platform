"""FastAPI endpoints for Agent 3: Transporter Discovery Agent."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.agent3.config import get_agent3_settings
from app.agent3.cost_anomaly import normalize_cost_breakdown
from app.agent3.graph import cancel_and_replace_transporter, run_discovery_pipeline
from app.agent3.llm import parse_regional_quote
from app.agent3.models import DiscoveryRun, Quotation, Transporter
from app.agent3.schemas import (
    Agent6DiscoveryHandoff,
    CancelAndReplaceRequest,
    DiscoveryRequest,
    InboundQuoteWebhookRequest,
    OperatorQuoteEntryRequest,
)
from app.database import get_db

router = APIRouter(prefix="/agent3", tags=["agent3"])


@router.post("/discover", response_model=Agent6DiscoveryHandoff)
async def discover_transporters(
    req: DiscoveryRequest,
    db: Session = Depends(get_db),
) -> Agent6DiscoveryHandoff:
    """Trigger Agent 3 discovery for a single shipment or consolidation group."""
    return await run_discovery_pipeline(db=db, request=req)


@router.post("/quotes/inbound")
async def ingest_inbound_quote(
    payload: InboundQuoteWebhookRequest,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Async transporter quote webhook (WhatsApp / SMS / Transporter App / API)."""
    run = db.get(DiscoveryRun, payload.discovery_run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Discovery run '{payload.discovery_run_id}' not found")

    transporter = db.get(Transporter, payload.quote.transporter_id)
    if not transporter:
        raise HTTPException(status_code=404, detail=f"Transporter '{payload.quote.transporter_id}' not found")

    settings = get_agent3_settings()
    now = datetime.now(timezone.utc)
    valid_until = (now + timedelta(minutes=settings.quote_validity_minutes)).isoformat()

    parsed = parse_regional_quote(
        raw_quote=payload.quote.model_dump(),
        preferred_language=transporter.preferred_language,
        ref_time=now,
        valid_until_iso=valid_until,
        settings=settings,
    )
    breakdown = normalize_cost_breakdown(
        parsed=parsed,
        candidate={"gstin": transporter.gstin},
        distance_km=50.0,
        is_multi_leg=run.is_multi_leg,
        settings=settings,
    )

    quote_id = f"QT_{uuid.uuid4().hex[:10].upper()}"
    db.add(
        Quotation(
            quote_id=quote_id,
            discovery_run_id=payload.discovery_run_id,
            leg_id=parsed.leg_id,
            transporter_id=parsed.transporter_id,
            vehicle_id=parsed.vehicle_id,
            source_channel=payload.quote.channel,
            raw_reply_text=payload.quote.raw_text,
            raw_language=payload.quote.language,
            parsed_quote_json=parsed.model_dump(),
            cost_breakdown_json=breakdown.model_dump(),
            total_landed_cost_inr=breakdown.total_known_landed_cost_inr,
            pickup_eta_iso=parsed.pickup_eta_iso,
            valid_until_iso=parsed.valid_until_iso,
            negotiation_round=parsed.negotiation_round,
            transporter_confirmed=parsed.transporter_confirmed,
            status="needs_clarification" if parsed.ambiguous_fields else "active",
        )
    )
    db.commit()

    return {
        "quote_id": quote_id,
        "status": "needs_clarification" if parsed.ambiguous_fields else "accepted",
        "parsed_quote": parsed.model_dump(),
        "total_landed_cost_inr": breakdown.total_known_landed_cost_inr,
    }


@router.post("/cancel-and-replace", response_model=Agent6DiscoveryHandoff)
async def cancel_and_replace(
    payload: CancelAndReplaceRequest,
    db: Session = Depends(get_db),
) -> Agent6DiscoveryHandoff:
    """Handle post-confirmation transporter cancellation and auto-trigger replacement search."""
    return await cancel_and_replace_transporter(db=db, payload=payload)


@router.post("/operator/quote")
async def operator_manual_quote_entry(
    payload: OperatorQuoteEntryRequest,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Human-operator manual quote entry (e.g., phone-assisted outreach)."""
    transporter = db.get(Transporter, payload.transporter_id)
    if not transporter:
        raise HTTPException(status_code=404, detail=f"Transporter '{payload.transporter_id}' not found")

    settings = get_agent3_settings()
    now = datetime.now(timezone.utc)
    valid_until = (now + timedelta(minutes=settings.quote_validity_minutes)).isoformat()

    raw_q = {
        "transporter_id": payload.transporter_id,
        "vehicle_id": payload.vehicle_id,
        "leg_id": payload.leg_id,
        "channel": "operator_phone",
        "transporter_confirmed": True,
        "structured_quote": {
            "quoted_base_price_inr": payload.quoted_base_price_inr,
            "pickup_eta_iso": payload.pickup_eta_iso,
            "inclusions": payload.inclusions,
            "exclusions": payload.exclusions,
            "payment_terms": f"entered_by_operator:{payload.operator_id}",
        },
    }
    parsed = parse_regional_quote(
        raw_quote=raw_q,
        preferred_language=transporter.preferred_language,
        ref_time=now,
        valid_until_iso=valid_until,
        settings=settings,
    )
    breakdown = normalize_cost_breakdown(
        parsed=parsed,
        candidate={"gstin": transporter.gstin},
        distance_km=50.0,
        is_multi_leg=False,
        settings=settings,
    )

    quote_id = f"QT_{uuid.uuid4().hex[:10].upper()}"
    db.add(
        Quotation(
            quote_id=quote_id,
            discovery_run_id=payload.discovery_run_id,
            leg_id=payload.leg_id,
            transporter_id=payload.transporter_id,
            vehicle_id=payload.vehicle_id,
            source_channel="operator_phone",
            raw_reply_text=payload.notes,
            parsed_quote_json=parsed.model_dump(),
            cost_breakdown_json=breakdown.model_dump(),
            total_landed_cost_inr=breakdown.total_known_landed_cost_inr,
            pickup_eta_iso=payload.pickup_eta_iso,
            valid_until_iso=valid_until,
            transporter_confirmed=True,
            status="active",
        )
    )
    db.commit()

    return {
        "quote_id": quote_id,
        "status": "active",
        "entered_by": payload.operator_id,
        "total_landed_cost_inr": breakdown.total_known_landed_cost_inr,
    }
