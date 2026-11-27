"""Bounded ReAct Agent 1 orchestration (LangGraph with LLM + deterministic local fallback)."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AgentSession
from app.schemas import (
    AgentResponse,
    CargoSpecs,
    ClarifyRequest,
    Coordinates,
    ExcludedMode,
    FirstMileOption,
    IntakeRequest,
    LocationEndpoint,
    SelectedFirstMile,
    ValidatedShipmentPayload,
)
from app.tools import (
    LOCATION_GAZETTEER,
    ask_user,
    check_road_accessibility,
    estimate_cargo_specs,
    find_first_mile_options,
    get_business_profile,
    resolve_location,
    submit_validated_shipment,
)

logger = logging.getLogger("agent1.agent")


# ---------------------------------------------------------------------------
# Natural-language / Telugu / Tenglish extraction helpers
# ---------------------------------------------------------------------------

PRODUCT_KEYWORDS: list[tuple[str, str, str]] = [
    ("wooden table", "wooden_table", "pieces"),
    ("tables", "wooden_table", "pieces"),
    ("table", "wooden_table", "pieces"),
    ("balla", "wooden_table", "pieces"),
    ("wooden chair", "wooden_chair", "pieces"),
    ("chairs", "wooden_chair", "pieces"),
    ("chair", "wooden_chair", "pieces"),
    ("kurchi", "wooden_chair", "pieces"),
    ("pickle", "pickle_box", "boxes"),
    ("avakaya", "pickle_box", "boxes"),
    ("grain", "grain_sack", "sacks"),
    ("paddy", "grain_sack", "sacks"),
    ("rice", "rice_bag", "bags"),
    ("biyyam", "rice_bag", "bags"),
    ("mirchi", "chilli_bag", "bags"),
    ("chilli", "chilli_bag", "bags"),
    ("packaged food", "packaged_food", "cartons"),
    ("snacks", "packaged_food", "cartons"),
]


def _extract_quantity_and_product(text: str, default_product: Optional[str] = None) -> tuple[Optional[str], Optional[float], str]:
    lower = (text or "").lower()
    qty: Optional[float] = None
    unit = "pieces"

    # Match numbers like "2 wooden tables", "5 boxes", "30 kg"
    m_kg = re.search(r"(\d+(?:\.\d+)?)\s*(kg|kgs|kilograms?)\b", lower)
    if m_kg:
        qty = float(m_kg.group(1))
        unit = "kg"

    m_num = re.search(r"\b(\d+(?:\.\d+)?)\b", lower)
    if qty is None and m_num:
        val = float(m_num.group(1))
        # Avoid mistaking phone numbers or pincodes for quantity
        if val <= 500:
            qty = val

    # Telugu number words
    telugu_nums = {"oka": 1, "rendu": 2, "moodu": 3, "nalugu": 4, "aidu": 5, "aaru": 6}
    if qty is None:
        for word, val in telugu_nums.items():
            if re.search(rf"\b{word}\b", lower):
                qty = float(val)
                break

    product: Optional[str] = None
    for kw, canonical, default_u in PRODUCT_KEYWORDS:
        if kw in lower:
            product = canonical
            if unit == "pieces":
                unit = default_u
            break

    if product is None and default_product and qty is not None:
        product = default_product

    return product, qty, unit


def _extract_destination(text: str) -> Optional[str]:
    lower = (text or "").lower()
    # Look for "to <city>" or "<city> ki" / "<city> ku" (Telugu/Tenglish)
    for city in LOCATION_GAZETTEER:
        if city == "pedakakani":
            continue
        if city in lower:
            return city.title()

    m_to = re.search(r"\bto\s+([a-zA-Z\s]{3,30})(?:,|\.|by|tomorrow|repu|within|$)", lower)
    if m_to:
        candidate = m_to.group(1).strip()
        if candidate and candidate not in {"send", "deliver", "ship"}:
            return candidate.title()
    return None


def _extract_deadline_iso(text: str, now: Optional[datetime] = None) -> Optional[str]:
    lower = (text or "").lower()
    ref = now or datetime.now(timezone.utc)

    # Explicit ISO date
    m_iso = re.search(r"\b(20\d{2}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})?)?)\b", text or "")
    if m_iso:
        raw_dt = m_iso.group(1)
        if len(raw_dt) == 10:
            return f"{raw_dt}T18:00:00+05:30"
        return raw_dt

    if any(w in lower for w in ("today", "ivala", "urgent", "same day", "within 24")):
        return (ref + timedelta(hours=18)).isoformat()
    if any(w in lower for w in ("tomorrow", "repu", "next day", "within 24h", "by morning")):
        return (ref + timedelta(hours=24)).isoformat()
    m_hours = re.search(r"within\s+(\d+)\s*h", lower)
    if m_hours:
        return (ref + timedelta(hours=int(m_hours.group(1)))).isoformat()
    m_days = re.search(r"within\s+(\d+)\s*days?", lower)
    if m_days:
        return (ref + timedelta(days=int(m_days.group(1)))).isoformat()
    if any(w in lower for w in ("3 days", "next week", "no rush", "normal")):
        return (ref + timedelta(days=3)).isoformat()
    return None


def _maybe_run_llm_extraction(raw_text: str, business_profile: dict[str, Any]) -> dict[str, Any]:
    """Optionally enrich extraction via Groq, OpenAI, or Gemini if API keys are configured."""
    settings = get_settings()
    if not raw_text or (
        not settings.groq_api_key
        and not settings.openai_api_key
        and not settings.gemini_api_key
    ):
        return {}

    prompt = (
        "Extract shipment fields from this rural Indian logistics request (English/Telugu/Tenglish). "
        "Return ONLY valid JSON with keys: product_type, quantity, unit, destination_text, deadline_hours_from_now, notes.\n"
        f"Business usual product: {business_profile.get('usual_product_type')}\n"
        f"Request: {raw_text}"
    )

    try:
        if settings.groq_api_key:
            from langchain_openai import ChatOpenAI

            llm = ChatOpenAI(
                api_key=settings.groq_api_key,
                base_url="https://api.groq.com/openai/v1",
                model=settings.llm_model or settings.groq_llm_model,
                temperature=0,
            )
            resp = llm.invoke(prompt)
            content = str(resp.content)
        elif settings.openai_api_key:
            from langchain_openai import ChatOpenAI

            llm = ChatOpenAI(
                api_key=settings.openai_api_key,
                model=settings.llm_model or "gpt-4o-mini",
                temperature=0,
            )
            resp = llm.invoke(prompt)
            content = str(resp.content)
        else:
            from langchain_google_genai import ChatGoogleGenerativeAI

            llm = ChatGoogleGenerativeAI(
                google_api_key=settings.gemini_api_key,
                model=settings.llm_model or "gemini-2.0-flash",
                temperature=0,
            )
            resp = llm.invoke(prompt)
            content = str(resp.content)

        m = re.search(r"\{.*\}", content, re.DOTALL)
        if m:
            return json.loads(m.group(0))
    except Exception as exc:
        logger.warning("LLM extraction fallback to local parser: %s", exc)
    return {}


# ---------------------------------------------------------------------------
# Bounded ReAct Runner (max 5 tool calls/turn, max 2 clarification turns)
# ---------------------------------------------------------------------------

class ShipmentUnderstandingAgent:
    """Bounded ReAct agent for turning unstructured rural requests into validated shipments."""

    def __init__(self, db: Session):
        self.db = db
        self.settings = get_settings()

    def _get_or_create_session(
        self,
        session_id: str,
        business_id: str,
        preferred_language: str,
    ) -> AgentSession:
        sess = self.db.get(AgentSession, session_id)
        if not sess:
            sess = AgentSession(
                session_id=session_id,
                business_id=business_id,
                preferred_language=preferred_language,
                clarification_turn=0,
                status="active",
                extracted_state={},
                conversation_history=[],
            )
            self.db.add(sess)
            self.db.commit()
            self.db.refresh(sess)
        return sess

    def handle_intake(self, req: IntakeRequest, transcript: Optional[str] = None) -> AgentResponse:
        sess = self._get_or_create_session(req.session_id, req.business_id, req.preferred_language)
        tool_calls = 0
        max_tools = self.settings.max_tool_calls_per_turn

        state: dict[str, Any] = dict(sess.extracted_state or {})
        effective_text = transcript or req.raw_text or ""

        # Merge structured form_data if provided
        if req.form_data:
            fd = req.form_data.model_dump(exclude_none=True)
            for k, v in fd.items():
                state[k] = v

        # Tool 1: get_business_profile
        biz: dict[str, Any] = state.get("business_profile") or {}
        if not biz and tool_calls < max_tools:
            biz = get_business_profile(self.db, req.business_id)
            tool_calls += 1
            if biz.get("found"):
                state["business_profile"] = biz

        # Optional LLM enrichment (does not count as external tool call)
        llm_fields = _maybe_run_llm_extraction(effective_text, biz)
        if llm_fields:
            for k in ("product_type", "quantity", "unit", "destination_text", "notes"):
                if llm_fields.get(k) and not state.get(k):
                    state[k] = llm_fields[k]
            if llm_fields.get("deadline_hours_from_now") and not state.get("deadline_iso"):
                hrs = float(llm_fields["deadline_hours_from_now"])
                state["deadline_iso"] = (datetime.now(timezone.utc) + timedelta(hours=hrs)).isoformat()

        # Local parser extraction for English/Telugu/Tenglish
        parsed_prod, parsed_qty, parsed_unit = _extract_quantity_and_product(
            effective_text,
            default_product=biz.get("usual_product_type"),
        )
        if parsed_prod and not state.get("product_type"):
            state["product_type"] = parsed_prod
        if parsed_qty and not state.get("quantity"):
            state["quantity"] = parsed_qty
        if parsed_unit and not state.get("unit"):
            state["unit"] = parsed_unit

        parsed_dest = _extract_destination(effective_text)
        if parsed_dest and not state.get("destination_text"):
            state["destination_text"] = parsed_dest

        parsed_deadline = _extract_deadline_iso(effective_text)
        if parsed_deadline and not state.get("deadline_iso"):
            state["deadline_iso"] = parsed_deadline

        # Tool 2: estimate_cargo_specs (if we have product_type and quantity)
        if state.get("product_type") and state.get("quantity") and not state.get("cargo"):
            if tool_calls < max_tools:
                cargo = estimate_cargo_specs(
                    product_type=state["product_type"],
                    quantity=float(state["quantity"]),
                    unit=state.get("unit", "pieces"),
                )
                # Override with user-provided weight/volume if present in form_data
                if state.get("weight_kg"):
                    cargo["weight_kg"] = float(state["weight_kg"])
                    cargo["estimation_source"] = "user_provided"
                if state.get("volume_cft"):
                    cargo["volume_cft"] = float(state["volume_cft"])
                state["cargo"] = cargo
                tool_calls += 1

        # Tool 3: resolve_location for pickup
        if not state.get("pickup") and tool_calls < max_tools:
            pickup_text = state.get("pickup_address") or biz.get("address_line") or biz.get("village_or_town") or ""
            gps_dict = req.device_gps.model_dump() if req.device_gps else None
            resolved_pickup = resolve_location(pickup_text, gps_dict)
            tool_calls += 1
            if resolved_pickup.get("resolved"):
                state["pickup"] = resolved_pickup

        # Tool 4: check_road_accessibility on pickup
        if state.get("pickup") and "is_remote_off_road" not in state["pickup"] and tool_calls < max_tools:
            access = check_road_accessibility(state["pickup"]["coords"])
            tool_calls += 1
            state["pickup"]["is_remote_off_road"] = access["is_remote_off_road"]
            state["pickup"]["max_vehicle_access"] = access["max_vehicle_access"]

        # Tool 5: If pickup is remote/off-road and we have cargo, find first-mile options within budget
        if (
            state.get("pickup", {}).get("is_remote_off_road")
            and state.get("cargo")
            and not state.get("selected_first_mile")
            and not state.get("first_mile_options")
            and tool_calls < max_tools
        ):
            fm_res = find_first_mile_options(
                db=self.db,
                coords=state["pickup"]["coords"],
                weight_kg=float(state["cargo"]["weight_kg"]),
                deadline_iso=state.get("deadline_iso"),
            )
            tool_calls += 1
            state["first_mile_options"] = fm_res["options"]
            state["excluded_modes"] = fm_res["excluded_modes"]

        # Resolve destination if we still have tool-call budget
        if state.get("destination_text") and not state.get("destination") and tool_calls < max_tools:
            resolved_dest = resolve_location(state["destination_text"], None)
            tool_calls += 1
            if resolved_dest.get("resolved"):
                state["destination"] = resolved_dest

        # Persist state and decide next action (clarify vs submit)
        return self._evaluate_and_respond(
            sess=sess,
            state=state,
            tool_calls=tool_calls,
            transcript=transcript,
        )

    def handle_clarify(self, req: ClarifyRequest) -> AgentResponse:
        sess = self.db.get(AgentSession, req.session_id)
        if not sess:
            return AgentResponse(
                session_id=req.session_id,
                status="fallback_to_form",
                clarification_turn=0,
                message="Session not found. Please submit via Quick Form.",
            )

        tool_calls = 0
        max_tools = self.settings.max_tool_calls_per_turn
        state: dict[str, Any] = dict(sess.extracted_state or {})

        # Apply confirmed fields
        if req.confirmed_fields:
            for k, v in req.confirmed_fields.items():
                if v is not None:
                    state[k] = v
            if any(k in req.confirmed_fields for k in ("product_type", "quantity", "unit", "weight_kg", "volume_cft")):
                if state.get("product_type") and state.get("quantity") and tool_calls < max_tools:
                    cargo = estimate_cargo_specs(
                        product_type=state["product_type"],
                        quantity=float(state["quantity"]),
                        unit=state.get("unit", "pieces"),
                    )
                    if req.confirmed_fields.get("weight_kg"):
                        cargo["weight_kg"] = float(req.confirmed_fields["weight_kg"])
                        cargo["estimation_source"] = "user_provided"
                    if req.confirmed_fields.get("volume_cft"):
                        cargo["volume_cft"] = float(req.confirmed_fields["volume_cft"])
                    state["cargo"] = cargo
                    tool_calls += 1

        # Apply reply_text parsing
        if req.reply_text:
            biz = state.get("business_profile") or {}
            p_prod, p_qty, p_unit = _extract_quantity_and_product(req.reply_text, biz.get("usual_product_type"))
            if p_prod and not state.get("product_type"):
                state["product_type"] = p_prod
            if p_qty and not state.get("quantity"):
                state["quantity"] = p_qty
            if p_unit and not state.get("unit"):
                state["unit"] = p_unit

            p_dest = _extract_destination(req.reply_text)
            if p_dest:
                state["destination_text"] = p_dest
                state.pop("destination", None)

            p_deadline = _extract_deadline_iso(req.reply_text)
            if p_deadline:
                state["deadline_iso"] = p_deadline

        # Re-estimate cargo if needed
        if state.get("product_type") and state.get("quantity") and not state.get("cargo") and tool_calls < max_tools:
            state["cargo"] = estimate_cargo_specs(
                product_type=state["product_type"],
                quantity=float(state["quantity"]),
                unit=state.get("unit", "pieces"),
            )
            tool_calls += 1

        # Resolve destination if needed
        if state.get("destination_text") and not state.get("destination") and tool_calls < max_tools:
            resolved_dest = resolve_location(state["destination_text"], None)
            tool_calls += 1
            if resolved_dest.get("resolved"):
                state["destination"] = resolved_dest

        # Apply selected_first_mile
        if req.selected_first_mile:
            sfm = req.selected_first_mile.model_dump()
            # If custom_pin or suggested without coords, try to enrich from first_mile_options
            if not sfm.get("coords") and sfm.get("option_id"):
                for opt in state.get("first_mile_options", []):
                    if opt.get("option_id") == sfm["option_id"]:
                        sfm["coords"] = opt["coords"]
                        sfm.setdefault("mandal", opt.get("mandal"))
                        sfm.setdefault("district", opt.get("district"))
                        break
            state["selected_first_mile"] = sfm

        return self._evaluate_and_respond(
            sess=sess,
            state=state,
            tool_calls=tool_calls,
            transcript=None,
        )

    def _evaluate_and_respond(
        self,
        sess: AgentSession,
        state: dict[str, Any],
        tool_calls: int,
        transcript: Optional[str],
    ) -> AgentResponse:
        max_tools = self.settings.max_tool_calls_per_turn
        pickup = state.get("pickup")
        dest = state.get("destination")
        cargo = state.get("cargo")
        deadline_iso = state.get("deadline_iso")
        is_remote = bool(pickup and pickup.get("is_remote_off_road"))
        selected_fm = state.get("selected_first_mile")

        # Check if we need first-mile options
        if is_remote and cargo and not selected_fm and tool_calls < max_tools:
            fm_res = find_first_mile_options(
                db=self.db,
                coords=pickup["coords"],
                weight_kg=float(cargo["weight_kg"]),
                deadline_iso=deadline_iso,
            )
            tool_calls += 1
            state["first_mile_options"] = fm_res["options"]
            state["excluded_modes"] = fm_res["excluded_modes"]

        missing: list[str] = []
        if not cargo:
            missing.append("cargo details (product type and quantity)")
        if not dest:
            missing.append("destination city or village")
        if not deadline_iso:
            missing.append("delivery deadline")
        if is_remote and not selected_fm:
            missing.append("first-mile handoff landmark")

        # Ready to submit via Tool 7!
        if not missing:
            payload = {
                "session_id": sess.session_id,
                "business_id": sess.business_id,
                "preferred_language": sess.preferred_language,
                "cargo": CargoSpecs(**cargo).model_dump(),
                "pickup": LocationEndpoint(
                    raw_text=pickup["raw_text"],
                    resolved_name=pickup["resolved_name"],
                    village_or_town=pickup.get("village_or_town"),
                    mandal=pickup.get("mandal"),
                    district=pickup.get("district"),
                    state=pickup.get("state", "Andhra Pradesh"),
                    coords=Coordinates(**pickup["coords"]),
                    is_remote_off_road=bool(pickup.get("is_remote_off_road", False)),
                    max_vehicle_access=pickup.get("max_vehicle_access", "large_truck"),
                ).model_dump(),
                "destination": LocationEndpoint(
                    raw_text=dest["raw_text"],
                    resolved_name=dest["resolved_name"],
                    village_or_town=dest.get("village_or_town"),
                    mandal=dest.get("mandal"),
                    district=dest.get("district"),
                    state=dest.get("state", "Andhra Pradesh"),
                    coords=Coordinates(**dest["coords"]),
                    is_remote_off_road=False,
                    max_vehicle_access="large_truck",
                ).model_dump(),
                "deadline_iso": deadline_iso,
                "first_mile_required": is_remote,
                "selected_first_mile": SelectedFirstMile(**selected_fm).model_dump() if selected_fm else None,
                "recipient_name": state.get("recipient_name"),
                "recipient_phone": state.get("recipient_phone"),
                "notes": state.get("notes"),
            }
            submit_res = submit_validated_shipment(self.db, payload)
            tool_calls += 1

            sess.status = "validated"
            sess.shipment_id = submit_res["shipment_id"]
            sess.extracted_state = state
            self.db.commit()

            return AgentResponse(
                session_id=sess.session_id,
                status="validated",
                clarification_turn=sess.clarification_turn,
                tool_calls_used=min(tool_calls, max_tools),
                transcript=transcript,
                estimated_fields=self._build_estimated_fields(state),
                shipment_id=submit_res["shipment_id"],
                shipment=ValidatedShipmentPayload(**submit_res["shipment"]),
                message=f"Shipment {submit_res['shipment_id']} validated and queued for dispatch.",
            )

        # Hard Guardrail: Max 2 clarification turns per session
        if sess.clarification_turn >= self.settings.max_clarification_turns:
            sess.status = "fallback_to_form"
            sess.extracted_state = state
            self.db.commit()
            return AgentResponse(
                session_id=sess.session_id,
                status="fallback_to_form",
                clarification_turn=sess.clarification_turn,
                tool_calls_used=min(tool_calls, max_tools),
                transcript=transcript,
                estimated_fields=self._build_estimated_fields(state),
                first_mile_options=[FirstMileOption(**o) for o in state.get("first_mile_options", [])],
                excluded_modes=[ExcludedMode(**e) for e in state.get("excluded_modes", [])],
                allow_custom_landmark=True,
                message=(
                    "Maximum clarification turns reached. Please review and complete "
                    "the remaining fields in the Quick Form: " + ", ".join(missing) + "."
                ),
            )

        # Otherwise ask_user (Tool 6)
        sess.clarification_turn += 1
        sess.status = "needs_clarification"
        sess.extracted_state = state
        self.db.commit()

        question = self._build_clarification_question(missing, state, is_remote)
        ask_payload = ask_user(
            question=question,
            estimated_fields=self._build_estimated_fields(state),
            first_mile_options=state.get("first_mile_options", []),
            allow_custom_landmark=True,
            excluded_modes=state.get("excluded_modes", []),
        )

        return AgentResponse(
            session_id=sess.session_id,
            status="needs_clarification",
            clarification_turn=sess.clarification_turn,
            tool_calls_used=min(tool_calls, max_tools),
            transcript=transcript,
            question=ask_payload["question"],
            estimated_fields=ask_payload["estimated_fields"],
            first_mile_options=[FirstMileOption(**o) for o in ask_payload["first_mile_options"]],
            excluded_modes=[ExcludedMode(**e) for e in ask_payload["excluded_modes"]],
            allow_custom_landmark=ask_payload["allow_custom_landmark"],
        )

    def _build_estimated_fields(self, state: dict[str, Any]) -> dict[str, Any]:
        cargo = state.get("cargo") or {}
        pickup = state.get("pickup") or {}
        dest = state.get("destination") or {}
        return {
            "product_type": state.get("product_type") or cargo.get("product_type"),
            "quantity": state.get("quantity") or cargo.get("quantity"),
            "unit": state.get("unit") or cargo.get("unit"),
            "weight_kg": cargo.get("weight_kg"),
            "volume_cft": cargo.get("volume_cft"),
            "pickup_address": pickup.get("resolved_name") or state.get("pickup_address"),
            "is_remote_off_road": pickup.get("is_remote_off_road"),
            "destination_text": dest.get("resolved_name") or state.get("destination_text"),
            "deadline_iso": state.get("deadline_iso"),
        }

    def _build_clarification_question(
        self,
        missing: list[str],
        state: dict[str, Any],
        is_remote: bool,
    ) -> str:
        parts: list[str] = []
        cargo = state.get("cargo")
        if cargo:
            parts.append(
                f"I estimated {cargo['quantity']} {cargo['unit']} of {cargo['product_type'].replace('_', ' ')} "
                f"(~{cargo['weight_kg']} kg, {cargo['volume_cft']} cft)."
            )
        if is_remote and not state.get("selected_first_mile"):
            parts.append(
                "Your workshop is on a narrow off-road lane. Please confirm the cargo details and choose a nearby first-mile handoff point (or pin a custom landmark)."
            )
        non_fm_missing = [m for m in missing if m != "first-mile handoff landmark"]
        if non_fm_missing:
            parts.append("Could you also provide: " + ", ".join(non_fm_missing) + "?")
        return " ".join(parts) if parts else "Please confirm your shipment details."
