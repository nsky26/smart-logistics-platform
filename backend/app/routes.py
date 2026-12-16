"""FastAPI routes for Agent 1 intake, clarification, and shipment retrieval."""

from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from sqlalchemy.orm import Session

from app.agent import ShipmentUnderstandingAgent
from app.database import get_db
from app.models import IdempotencyRecord, ShipmentRecord
from app.schemas import AgentResponse, ClarifyRequest, DeviceGPS, FormDataPayload, IntakeRequest
from app.stt import transcribe_audio

router = APIRouter(prefix="/api/v1", tags=["agent1"])


def _inline_schema(model_cls) -> dict[str, Any]:
    """Return a JSON schema with $defs inlined so Swagger UI resolves all nested types."""
    raw = model_cls.model_json_schema()
    defs = raw.pop("$defs", {})

    def _resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                ref_name = node["$ref"].split("/")[-1]
                return _resolve(defs.get(ref_name, {}))
            return {k: _resolve(v) for k, v in node.items()}
        if isinstance(node, list):
            return [_resolve(item) for item in node]
        return node

    return _resolve(raw)


def _check_idempotency(
    db: Session,
    session_id: str,
    client_request_id: str,
    endpoint: str,
) -> Optional[dict[str, Any]]:
    rec = (
        db.query(IdempotencyRecord)
        .filter(
            IdempotencyRecord.session_id == session_id,
            IdempotencyRecord.client_request_id == client_request_id,
            IdempotencyRecord.endpoint == endpoint,
        )
        .first()
    )
    return rec.response_payload if rec else None


def _save_idempotency(
    db: Session,
    session_id: str,
    client_request_id: str,
    endpoint: str,
    response: AgentResponse,
) -> None:
    rec = IdempotencyRecord(
        session_id=session_id,
        client_request_id=client_request_id,
        endpoint=endpoint,
        response_payload=response.model_dump(mode="json"),
    )
    db.add(rec)
    db.commit()


@router.post(
    "/agent/intake",
    response_model=AgentResponse,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": _inline_schema(IntakeRequest),
                    "example": {
                        "session_id": "demo_sess_001",
                        "client_request_id": "req_001",
                        "business_id": "BUS_042",
                        "preferred_language": "te-en",
                        "input_mode": "chat",
                        "device_gps": {
                            "lat": 16.3422,
                            "lng": 80.4914,
                            "accuracy_meters": 15.0,
                            "is_at_pickup_location": True,
                        },
                        "raw_text": "Rendu wooden tables Vijayawada ki repu pampali",
                    },
                },
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["session_id", "client_request_id", "business_id"],
                        "properties": {
                            "session_id": {"type": "string"},
                            "client_request_id": {"type": "string"},
                            "business_id": {"type": "string"},
                            "preferred_language": {"type": "string", "default": "te-en"},
                            "input_mode": {"type": "string", "default": "voice"},
                            "device_gps": {"type": "string", "description": "JSON string of DeviceGPS"},
                            "raw_text": {"type": "string"},
                            "audio_file": {"type": "string", "format": "binary"},
                        },
                    }
                },
            },
        }
    },
)
async def agent_intake(
    request: Request,
    db: Session = Depends(get_db),
) -> AgentResponse:
    """Accept JSON or multipart/form-data (for .m4a voice notes) and run Agent 1."""
    content_type = request.headers.get("content-type", "")
    transcript: Optional[str] = None

    if "multipart/form-data" in content_type:
        form = await request.form()
        session_id = str(form.get("session_id") or "")
        client_request_id = str(form.get("client_request_id") or "")
        business_id = str(form.get("business_id") or "")
        preferred_language = str(form.get("preferred_language") or "en")
        input_mode = str(form.get("input_mode") or "voice")
        timestamp_utc = str(form.get("timestamp_utc")) if form.get("timestamp_utc") else None
        raw_text = str(form.get("raw_text")) if form.get("raw_text") else None

        device_gps_raw = form.get("device_gps")
        device_gps = None
        if device_gps_raw:
            device_gps = DeviceGPS(**json.loads(str(device_gps_raw)))

        form_data_raw = form.get("form_data")
        form_data = None
        if form_data_raw:
            form_data = FormDataPayload(**json.loads(str(form_data_raw)))

        audio_file = form.get("audio_file")
        if isinstance(audio_file, UploadFile) or hasattr(audio_file, "read"):
            audio_bytes = await audio_file.read()  # type: ignore[union-attr]
            filename = getattr(audio_file, "filename", None) or "recording.m4a"
            if audio_bytes:
                transcript = await transcribe_audio(
                    audio_bytes=audio_bytes,
                    filename=filename,
                    preferred_language=preferred_language,
                )

        if not session_id or not client_request_id or not business_id:
            raise HTTPException(
                status_code=422,
                detail="session_id, client_request_id, and business_id are required",
            )

        intake_req = IntakeRequest(
            session_id=session_id,
            client_request_id=client_request_id,
            business_id=business_id,
            preferred_language=preferred_language,
            input_mode=input_mode,  # type: ignore[arg-type]
            timestamp_utc=timestamp_utc,
            device_gps=device_gps,
            raw_text=raw_text,
            form_data=form_data,
        )
    else:
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON payload: {exc}") from exc
        intake_req = IntakeRequest(**body)

    cached = _check_idempotency(
        db, intake_req.session_id, intake_req.client_request_id, "intake"
    )
    if cached:
        return AgentResponse(**cached)

    agent = ShipmentUnderstandingAgent(db)
    resp = agent.handle_intake(intake_req, transcript=transcript)
    _save_idempotency(db, intake_req.session_id, intake_req.client_request_id, "intake", resp)
    return resp


@router.post("/agent/clarify", response_model=AgentResponse)
def agent_clarify(
    req: ClarifyRequest,
    db: Session = Depends(get_db),
) -> AgentResponse:
    """Accept clarification replies and selected_first_mile landmark."""
    cached = _check_idempotency(db, req.session_id, req.client_request_id, "clarify")
    if cached:
        return AgentResponse(**cached)

    agent = ShipmentUnderstandingAgent(db)
    resp = agent.handle_clarify(req)
    _save_idempotency(db, req.session_id, req.client_request_id, "clarify", resp)
    return resp


@router.get("/shipments/{shipment_id}")
def get_shipment(shipment_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch a validated shipment record by ID."""
    row = db.get(ShipmentRecord, shipment_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"Shipment '{shipment_id}' not found")
    return {
        "shipment_id": row.shipment_id,
        "session_id": row.session_id,
        "business_id": row.business_id,
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "payload": row.payload,
    }
