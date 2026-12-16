"""All 8 async LangGraph nodes for Agent 3: Transporter Discovery Agent."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.agent3.cache import IdempotencyAndQuoteCache
from app.agent3.config import Agent3Settings, get_agent3_settings
from app.agent3.connectors import get_default_connectors
from app.agent3.cost_anomaly import detect_quote_anomalies, normalize_cost_breakdown
from app.agent3.discovery import (
    detect_ambiguous_locations,
    hierarchical_geo_filter,
    plan_route_legs,
)
from app.agent3.filters import run_stage1_filters
from app.agent3.llm import generate_explanations_and_escalation, parse_regional_quote
from app.agent3.models import AvailabilityRequest, DiscoveryRun, Quotation
from app.agent3.ranking import rank_leg_candidates
from app.agent3.schemas import (
    Agent6DiscoveryHandoff,
    DiscoveryRequest,
    DiscoveryStatus,
    LegShortlist,
    RouteLeg,
)
from app.agent3.state import Agent3State


def _parse_iso(dt_str: str) -> datetime:
    dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _mask_pii_summary(req: DiscoveryRequest) -> dict[str, Any]:
    return {
        "reference_id": req.reference_id,
        "request_type": req.request_type,
        "pickup_district": req.pickup.district,
        "pickup_state": req.pickup.state,
        "destination_district": req.destination.district,
        "destination_state": req.destination.state,
        "product_type": req.cargo.product_type,
        "total_weight_kg": req.cargo.total_weight_kg,
        "total_volume_cft": req.cargo.total_volume_cft,
        "deadline_iso": req.deadline_iso,
    }


class Agent3Nodes:
    """Container for all 8 async LangGraph nodes."""

    def __init__(
        self,
        db: Session,
        settings: Agent3Settings | None = None,
        cache: IdempotencyAndQuoteCache | None = None,
    ):
        self.db = db
        self.settings = settings or get_agent3_settings()
        self.cache = cache or IdempotencyAndQuoteCache(self.settings)

    async def node1_geo_discovery(self, state: Agent3State) -> Agent3State:
        req = DiscoveryRequest(**state["request"])
        audit = list(state.get("audit_log", []))

        ambiguous = detect_ambiguous_locations(req)
        is_multi_leg, legs = plan_route_legs(req)
        connectors = get_default_connectors()

        raw_pool: list[dict[str, Any]] = []
        for conn in connectors:
            for leg in legs:
                found = await conn.search_candidates(
                    db=self.db,
                    origin_lat=leg.origin.lat,
                    origin_lng=leg.origin.lng,
                    radius_km=self.settings.radius_interstate_km,
                    dest_lat=leg.destination.lat,
                    dest_lng=leg.destination.lng,
                )
                raw_pool.extend(found)

        # Deduplicate by (transporter_id, vehicle_id) before per-leg geo filtering
        dedup: dict[tuple[str, str], dict[str, Any]] = {}
        for item in raw_pool:
            dedup[(item["transporter_id"], item["vehicle_id"])] = item
        unique_pool = list(dedup.values())

        discovered: list[dict[str, Any]] = []
        highest_level = "village"
        level_order = ["village", "mandal", "town_hub", "district", "interstate"]
        adjustments: list[str] = []

        for leg in legs:
            lvl, matched, adj = hierarchical_geo_filter(
                unique_pool,
                leg,
                self.settings,
                peak_season=req.peak_season,
            )
            if level_order.index(lvl) > level_order.index(highest_level):
                highest_level = lvl
            discovered.extend(matched)
            adjustments.extend(adj)

        audit.append(
            f"Node1: Planned {len(legs)} leg(s) (multi_leg={is_multi_leg}), "
            f"discovered {len(discovered)} candidate(s) at geo_level={highest_level}."
        )
        return {
            "ambiguous_locations": ambiguous,
            "is_multi_leg": is_multi_leg,
            "route_legs": [l.model_dump() for l in legs],
            "geo_search_level": highest_level,
            "discovered_candidates": discovered,
            "peak_season_adjustments": list(dict.fromkeys(adjustments)),
            "audit_log": audit,
        }

    async def node2_stage1_filter(self, state: Agent3State) -> Agent3State:
        req = DiscoveryRequest(**state["request"])
        ref_time = _parse_iso(state["reference_time_iso"])
        legs_by_id = {l["leg_id"]: RouteLeg(**l) for l in state.get("route_legs", [])}
        audit = list(state.get("audit_log", []))

        if state.get("ambiguous_locations"):
            audit.append("Node2: Skipped Stage 1 due to ambiguous village location.")
            return {
                "passed_candidates": [],
                "rejected_candidates": [],
                "stage1_escalation_reasons": list(state["ambiguous_locations"]),
                "audit_log": audit,
            }

        passed, rejected, esc_reasons = run_stage1_filters(
            candidates=state.get("discovered_candidates", []),
            legs_by_id=legs_by_id,
            req=req,
            ref_time=ref_time,
            settings=self.settings,
        )
        if req.cargo.is_regulated_or_high_value:
            esc_reasons.append("High-value or regulated cargo requires manual operator sign-off.")

        audit.append(
            f"Node2: Stage 1 passed={len(passed)}, rejected={len(rejected)}, escalations={len(esc_reasons)}."
        )
        return {
            "passed_candidates": passed,
            "rejected_candidates": rejected,
            "stage1_escalation_reasons": esc_reasons,
            "audit_log": audit,
        }

    async def node3_async_outreach(self, state: Agent3State) -> Agent3State:
        req = DiscoveryRequest(**state["request"])
        ref_time = _parse_iso(state["reference_time_iso"])
        run_id = state["run_id"]
        audit = list(state.get("audit_log", []))

        outreach_records: list[dict[str, Any]] = []
        passed = state.get("passed_candidates", [])

        for cand in passed:
            tid = cand["transporter_id"]
            vid = cand["vehicle_id"]
            leg_id = cand["leg_id"]
            idem_key = f"agent3:{req.reference_id}:{leg_id}:{tid}:{vid}:r1"

            if self.cache.set_if_absent(idem_key, {"run_id": run_id}):
                channel = (
                    "api"
                    if cand["operator_type"] in ("3pl_api", "ondc_lsp", "regional_ptl_ftl", "national_ptl_ftl")
                    else "whatsapp"
                )
                req_id = f"AREQ_{uuid.uuid4().hex[:10].upper()}"
                expires_at = ref_time + timedelta(seconds=int(self.settings.outreach_timeout_seconds))
                existing_db = (
                    self.db.query(AvailabilityRequest)
                    .filter(AvailabilityRequest.idempotency_key == idem_key)
                    .first()
                )
                if not existing_db:
                    self.db.add(
                        AvailabilityRequest(
                            request_id=req_id,
                            discovery_run_id=run_id,
                            leg_id=leg_id,
                            transporter_id=tid,
                            vehicle_id=vid,
                            channel=channel,
                            idempotency_key=idem_key,
                            status="sent",
                            negotiation_round=1,
                            outbound_payload={"masked_route": _mask_pii_summary(req), "leg_id": leg_id},
                            sent_at=ref_time,
                            expires_at=expires_at,
                        )
                    )
                outreach_records.append(
                    {
                        "request_id": req_id,
                        "transporter_id": tid,
                        "vehicle_id": vid,
                        "leg_id": leg_id,
                        "channel": channel,
                        "idempotency_key": idem_key,
                    }
                )

        self.db.commit()

        # Filter inbound quotes: only accept quotes for passed candidates and NOT expired
        passed_keys = {(c["transporter_id"], c["leg_id"]) for c in passed}
        valid_inbound: list[dict[str, Any]] = []
        for q in req.inbound_quotes:
            if (q.transporter_id, q.leg_id) not in passed_keys:
                continue
            if q.valid_until_iso and _parse_iso(q.valid_until_iso) <= ref_time:
                audit.append(f"Node3: Rejected expired quote from {q.transporter_id} ({q.valid_until_iso}).")
                continue
            valid_inbound.append(q.model_dump())

        audit.append(
            f"Node3: Dispatched {len(outreach_records)} idempotent outreach request(s); "
            f"received {len(valid_inbound)} live non-expired quote(s)."
        )
        return {
            "outreach_records": outreach_records,
            "raw_inbound_quotes": valid_inbound,
            "audit_log": audit,
        }

    async def node4_parse_quotes(self, state: Agent3State) -> Agent3State:
        ref_time = _parse_iso(state["reference_time_iso"])
        default_valid_until = (ref_time + timedelta(minutes=self.settings.quote_validity_minutes)).isoformat()
        cand_map = {(c["transporter_id"], c["leg_id"]): c for c in state.get("passed_candidates", [])}
        audit = list(state.get("audit_log", []))

        parsed_list: list[dict[str, Any]] = []
        clarifications: list[dict[str, Any]] = []

        for raw_q in state.get("raw_inbound_quotes", []):
            cand = cand_map.get((raw_q["transporter_id"], raw_q.get("leg_id", "LEG_1")), {})
            pref_lang = cand.get("preferred_language") or raw_q.get("language") or "te"
            parsed = parse_regional_quote(
                raw_quote=raw_q,
                preferred_language=pref_lang,
                ref_time=ref_time,
                valid_until_iso=default_valid_until,
                settings=self.settings,
            )
            parsed_list.append(parsed.model_dump())
            if parsed.clarification_message:
                clarifications.append(
                    {
                        "transporter_id": parsed.transporter_id,
                        "language": parsed.preferred_language,
                        "message": parsed.clarification_message,
                        "ambiguous_fields": parsed.ambiguous_fields,
                    }
                )

        audit.append(
            f"Node4: Parsed {len(parsed_list)} quote(s); generated {len(clarifications)} clarification prompt(s)."
        )
        return {
            "parsed_quotes": parsed_list,
            "clarification_messages": clarifications,
            "audit_log": audit,
        }

    async def node5_cost_and_anomaly(self, state: Agent3State) -> Agent3State:
        legs_by_id = {l["leg_id"]: RouteLeg(**l) for l in state.get("route_legs", [])}
        cand_map = {(c["transporter_id"], c["leg_id"]): c for c in state.get("passed_candidates", [])}
        is_multi_leg = bool(state.get("is_multi_leg"))
        audit = list(state.get("audit_log", []))

        parsed_quotes = state.get("parsed_quotes", [])
        prices_by_leg: dict[str, list[float]] = {}
        for pq in parsed_quotes:
            if pq.get("quoted_base_price_inr"):
                prices_by_leg.setdefault(pq["leg_id"], []).append(float(pq["quoted_base_price_inr"]))

        normalized: list[dict[str, Any]] = []
        anomaly_escalations: list[str] = []

        for pq_dict in parsed_quotes:
            from app.agent3.schemas import ParsedQuote

            pq = ParsedQuote(**pq_dict)
            cand = cand_map.get((pq.transporter_id, pq.leg_id))
            if not cand:
                continue
            leg = legs_by_id[pq.leg_id]
            breakdown = normalize_cost_breakdown(
                parsed=pq,
                candidate=cand,
                distance_km=leg.distance_km,
                is_multi_leg=is_multi_leg,
                settings=self.settings,
            )
            baseline_est = max(750.0, 500.0 + leg.distance_km * 25.0)
            comps = [p for p in prices_by_leg.get(pq.leg_id, []) if p != pq.quoted_base_price_inr]
            anomaly = detect_quote_anomalies(
                parsed=pq,
                breakdown=breakdown,
                comparable_prices=comps,
                baseline_estimate_inr=baseline_est,
                settings=self.settings,
            )
            if anomaly.requires_human_review:
                anomaly_escalations.append(
                    f"Anomalous quote from {pq.transporter_id} on {pq.leg_id}: {'; '.join(anomaly.flags)}"
                )

            normalized.append(
                {
                    "quote_id": f"QT_{uuid.uuid4().hex[:10].upper()}",
                    "leg_id": pq.leg_id,
                    "candidate": cand,
                    "parsed_quote": pq.model_dump(),
                    "cost_breakdown": breakdown.model_dump(),
                    "total_landed_cost_inr": breakdown.total_known_landed_cost_inr,
                    "anomaly_report": anomaly.model_dump(),
                }
            )

        audit.append(
            f"Node5: Normalized {len(normalized)} quote(s); anomaly_escalations={len(anomaly_escalations)}."
        )
        return {
            "normalized_quotes": normalized,
            "anomaly_escalation_reasons": anomaly_escalations,
            "audit_log": audit,
        }

    async def node6_stage2_ranking(self, state: Agent3State) -> Agent3State:
        req = DiscoveryRequest(**state["request"])
        legs = [RouteLeg(**l) for l in state.get("route_legs", [])]
        audit = list(state.get("audit_log", []))

        by_leg: dict[str, list[dict[str, Any]]] = {l.leg_id: [] for l in legs}
        for item in state.get("normalized_quotes", []):
            # Only rank quotes that have a valid positive price and are confirmed
            if item["total_landed_cost_inr"] > 0 and item["parsed_quote"].get("transporter_confirmed", True):
                by_leg.setdefault(item["leg_id"], []).append(item)

        shortlists: list[LegShortlist] = []
        for leg in legs:
            sl = rank_leg_candidates(
                leg=leg,
                items=by_leg.get(leg.leg_id, []),
                deadline_iso=req.deadline_iso,
                peak_season=req.peak_season,
                settings=self.settings,
            )
            shortlists.append(sl)

        no_verified = any(sl.no_verified_option for sl in shortlists) or not shortlists
        audit.append(
            f"Node6: Ranked {len(shortlists)} leg(s); no_verified_available={no_verified}."
        )
        return {
            "shortlists_by_leg": [s.model_dump() for s in shortlists],
            "no_verified_available": no_verified,
            "audit_log": audit,
        }

    async def node7_explain_and_escalate(self, state: Agent3State) -> Agent3State:
        shortlists = [LegShortlist(**s) for s in state.get("shortlists_by_leg", [])]
        audit = list(state.get("audit_log", []))

        esc_reasons: list[str] = []
        esc_reasons.extend(state.get("stage1_escalation_reasons", []))
        esc_reasons.extend(state.get("anomaly_escalation_reasons", []))
        if state.get("no_verified_available"):
            esc_reasons.append("no_verified_transporter_available: No verified & quoted transporter found for one or more legs.")

        clar_qs = [c["message"] for c in state.get("clarification_messages", []) if c.get("message")]
        updated_shortlists, ticket = generate_explanations_and_escalation(
            shortlists=shortlists,
            escalation_reasons=list(dict.fromkeys(esc_reasons)),
            clarification_questions=clar_qs,
            settings=self.settings,
        )

        audit.append(f"Node7: Generated explanations; escalation_required={ticket.escalation_required}.")
        return {
            "shortlists_by_leg": [s.model_dump() for s in updated_shortlists],
            "escalation_ticket": ticket.model_dump(),
            "audit_log": audit,
        }

    async def node8_persist_and_handoff(self, state: Agent3State) -> Agent3State:
        req = DiscoveryRequest(**state["request"])
        run_id = state["run_id"]
        now_iso = datetime.now(timezone.utc).isoformat()
        audit = list(state.get("audit_log", []))

        shortlists = [LegShortlist(**s) for s in state.get("shortlists_by_leg", [])]
        ticket_dict = state.get("escalation_ticket", {})
        no_verified = bool(state.get("no_verified_available"))

        if state.get("ambiguous_locations"):
            status: DiscoveryStatus = "clarification_required"
        elif no_verified:
            status = "no_verified_transporter_available"
        elif ticket_dict.get("escalation_required"):
            status = "escalated_to_operator"
        else:
            status = "verified_options_found"

        # Persist normalized quotations
        for item in state.get("normalized_quotes", []):
            pq = item["parsed_quote"]
            anom = item["anomaly_report"]
            self.db.add(
                Quotation(
                    quote_id=item["quote_id"],
                    discovery_run_id=run_id,
                    leg_id=item["leg_id"],
                    transporter_id=pq["transporter_id"],
                    vehicle_id=item["candidate"]["vehicle_id"],
                    source_channel="whatsapp",
                    parsed_quote_json=pq,
                    cost_breakdown_json=item["cost_breakdown"],
                    total_landed_cost_inr=item["total_landed_cost_inr"],
                    pickup_eta_iso=pq.get("pickup_eta_iso"),
                    valid_until_iso=pq["valid_until_iso"],
                    negotiation_round=pq.get("negotiation_round", 1),
                    transporter_confirmed=bool(pq.get("transporter_confirmed", True)),
                    is_anomalous=bool(anom.get("is_anomalous", False)),
                    anomaly_flags=anom.get("flags", []),
                    status="needs_clarification" if pq.get("ambiguous_fields") else "active",
                )
            )

        handoff = Agent6DiscoveryHandoff(
            run_id=run_id,
            request_type=req.request_type,
            reference_id=req.reference_id,
            status=status,
            geo_search_level_reached=state.get("geo_search_level", "village"),  # type: ignore[arg-type]
            is_multi_leg=bool(state.get("is_multi_leg")),
            shortlists_by_leg=shortlists,
            rejected_candidates=state.get("rejected_candidates", []),  # type: ignore[arg-type]
            escalation=ticket_dict,  # type: ignore[arg-type]
            peak_season_adjustments=state.get("peak_season_adjustments", []),
            audit_summary=audit,
            generated_at_iso=now_iso,
        )

        self.db.add(
            DiscoveryRun(
                run_id=run_id,
                request_type=req.request_type,
                reference_id=req.reference_id,
                status=status,
                geo_search_level=state.get("geo_search_level", "village"),
                is_multi_leg=bool(state.get("is_multi_leg")),
                escalation_required=bool(ticket_dict.get("escalation_required", False)),
                escalation_reasons=ticket_dict.get("reasons", []),
                masked_input_summary=_mask_pii_summary(req),
                handoff_payload=handoff.model_dump(),
                audit_log=audit,
            )
        )
        self.db.commit()

        return {
            "handoff_payload": handoff.model_dump(),
            "audit_log": audit,
        }
