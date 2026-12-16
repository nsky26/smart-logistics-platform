"""Stage 1: Deterministic hard-constraint filtering for Node 2."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.agent3.config import Agent3Settings
from app.agent3.schemas import DiscoveryRequest, RouteLeg

REQUIRED_CORE_DOCS = (
    "rc",
    "driving_licence",
    "goods_carriage_permit",
    "fitness_certificate",
    "motor_insurance",
    "puc",
)

ROAD_CLASS_ORDER = {
    "village_unpaved": 0,
    "rural_paved": 1,
    "town_hub_road": 2,
    "highway_only": 3,
}


def _parse_iso(dt_str: str | None) -> datetime | None:
    if not dt_str:
        return None
    dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def check_document_gate(
    candidate: dict[str, Any],
    ref_time: datetime,
    is_interstate: bool,
) -> list[str]:
    """Verify required documents exist, are verified (not self-declared), and unexpired."""
    failures: list[str] = []
    docs_by_type: dict[str, list[dict[str, Any]]] = {}
    for d in candidate.get("documents", []):
        docs_by_type.setdefault(d["doc_type"], []).append(d)

    required = list(REQUIRED_CORE_DOCS)
    if is_interstate:
        required.append("interstate_permit")
    if candidate.get("gstin"):
        required.append("gst_certificate")

    for doc_type in required:
        entries = docs_by_type.get(doc_type, [])
        if not entries:
            failures.append(f"Missing required document: {doc_type}")
            continue
        valid_found = False
        reasons_for_type: list[str] = []
        for entry in entries:
            if entry.get("is_self_declared", True):
                reasons_for_type.append(f"{doc_type} is self-declared/unverified")
                continue
            if entry.get("verified_status") != "verified":
                reasons_for_type.append(f"{doc_type} status is {entry.get('verified_status')}")
                continue
            exp = _parse_iso(entry.get("expires_at"))
            if exp and exp <= ref_time:
                reasons_for_type.append(f"{doc_type} expired on {exp.date().isoformat()}")
                continue
            valid_found = True
            break
        if not valid_found:
            failures.extend(reasons_for_type or [f"No valid verified {doc_type}"])
    return failures


def check_vehicle_and_cargo(candidate: dict[str, Any], req: DiscoveryRequest) -> list[str]:
    failures: list[str] = []
    cargo = req.cargo
    if float(candidate["payload_capacity_kg"]) < cargo.total_weight_kg:
        failures.append(
            f"Payload capacity {candidate['payload_capacity_kg']} kg < required {cargo.total_weight_kg} kg"
        )
    if float(candidate["volume_capacity_cft"]) < cargo.total_volume_cft:
        failures.append(
            f"Volume capacity {candidate['volume_capacity_cft']} cft < required {cargo.total_volume_cft} cft"
        )

    if cargo.required_body_type and candidate["body_type"] != cargo.required_body_type:
        # Refrigerated/covered can satisfy open if needed, but never open for covered/refrigerated
        if not (cargo.required_body_type == "open" and candidate["body_type"] in ("covered", "ventilated")):
            failures.append(
                f"Body type '{candidate['body_type']}' does not match required '{cargo.required_body_type}'"
            )

    prohibited = {c.lower() for c in candidate.get("prohibited_cargo_types", [])}
    accepted = {c.lower() for c in candidate.get("accepted_cargo_types", [])}
    cat = cargo.category.lower()
    if cat in prohibited or cargo.product_type.lower() in prohibited:
        failures.append(f"Cargo category '{cargo.category}' is prohibited for vehicle {candidate['vehicle_id']}")
    if accepted and "all" not in accepted and cat not in accepted:
        if not (cat == "general" and "general" in accepted):
            failures.append(f"Cargo category '{cargo.category}' not in vehicle accepted categories")
    return failures


def check_road_accessibility(
    candidate: dict[str, Any],
    leg: RouteLeg,
    req: DiscoveryRequest,
) -> tuple[list[str], list[str]]:
    """Return (hard_failures, warnings_for_confirmation)."""
    failures: list[str] = []
    warnings: list[str] = []

    veh_cap_level = ROAD_CLASS_ORDER.get(candidate.get("road_class_capability", "rural_paved"), 1)
    for end_label, pt in (("origin", leg.origin), ("destination", leg.destination)):
        pt_level = ROAD_CLASS_ORDER.get(pt.road_class, 1)
        if veh_cap_level > pt_level:
            failures.append(
                f"Vehicle road capability '{candidate.get('road_class_capability')}' cannot access "
                f"{end_label} road class '{pt.road_class}'"
            )
        if pt.road_width_meters is not None and float(candidate.get("max_width_meters", 2.1)) > pt.road_width_meters:
            failures.append(
                f"Vehicle width {candidate['max_width_meters']}m exceeds {end_label} road width {pt.road_width_meters}m"
            )
        if pt.bridge_weight_limit_kg is not None and (
            float(candidate["payload_capacity_kg"]) > pt.bridge_weight_limit_kg
        ):
            failures.append(
                f"Vehicle payload {candidate['payload_capacity_kg']}kg exceeds {end_label} bridge limit {pt.bridge_weight_limit_kg}kg"
            )
        if not pt.road_serviceability_confirmed:
            warnings.append(
                f"Physical road serviceability at {end_label} ({pt.village_or_town or 'endpoint'}) is unconfirmed; local check required."
            )
        if pt.heavy_vehicle_restricted_hours and candidate.get("vehicle_type") in ("eicher_19ft", "hgv_truck"):
            warnings.append(
                f"Heavy-vehicle entry restriction at {end_label}: {pt.heavy_vehicle_restricted_hours}"
            )

    if req.monsoon_season and not candidate.get("monsoon_capable", True):
        failures.append("Vehicle is not cleared for monsoon rural road conditions")
    if req.ghat_route and not candidate.get("ghat_capable", True):
        failures.append("Vehicle is not cleared for ghat/hill road restrictions")

    return failures, warnings


def check_interstate_and_fraud(
    candidate: dict[str, Any],
    leg: RouteLeg,
    req: DiscoveryRequest,
    settings: Agent3Settings,
    seen_phones: dict[str, str],
    seen_regs: dict[str, str],
) -> tuple[list[str], list[str]]:
    """Return (hard_failures, escalation_flags)."""
    failures: list[str] = []
    escalations: list[str] = []

    is_interstate = leg.origin.state.strip().lower() != leg.destination.state.strip().lower()
    if is_interstate and not candidate.get("interstate_permitted", False):
        failures.append("Transporter lacks interstate permit for cross-state leg")
    if req.cargo.cargo_value_inr >= settings.eway_bill_threshold_inr and not candidate.get("eway_bill_ready", False):
        failures.append(
            f"Cargo value INR {req.cargo.cargo_value_inr:.0f} >= threshold INR {settings.eway_bill_threshold_inr:.0f}, "
            "but transporter is not e-way bill ready"
        )

    if candidate.get("verification_status") != "verified":
        failures.append(f"Transporter verification_status is '{candidate.get('verification_status')}'")

    if candidate.get("duplicate_flag"):
        escalations.append(
            f"Fraud/duplicate flag on transporter {candidate['transporter_id']}: "
            f"{candidate.get('duplicate_reason') or 'flagged account'}"
        )
        failures.append("Blocked pending duplicate/fraud human review")

    phone = str(candidate.get("phone_number", "")).strip()
    tid = candidate["transporter_id"]
    if phone:
        if phone in seen_phones and seen_phones[phone] != tid:
            escalations.append(f"Duplicate mobile number {phone} shared between {seen_phones[phone]} and {tid}")
            failures.append("Duplicate mobile number detected")
        else:
            seen_phones[phone] = tid

    reg = str(candidate.get("registration_number", "")).strip().upper()
    if reg:
        if reg in seen_regs and seen_regs[reg] != tid:
            escalations.append(f"Conflicting ownership: vehicle {reg} registered to {seen_regs[reg]} and {tid}")
            failures.append("Duplicate/conflicting vehicle registration detected")
        else:
            seen_regs[reg] = tid

    return failures, escalations


def run_stage1_filters(
    candidates: list[dict[str, Any]],
    legs_by_id: dict[str, RouteLeg],
    req: DiscoveryRequest,
    ref_time: datetime,
    settings: Agent3Settings,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Run all deterministic Stage 1 gates. Returns (passed, rejected, escalation_reasons)."""
    passed: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    escalation_reasons: list[str] = []

    seen_phones: dict[str, str] = {}
    seen_regs: dict[str, str] = {}
    excluded_ids = set(req.excluded_transporter_ids)

    for cand in candidates:
        tid = cand["transporter_id"]
        vid = cand["vehicle_id"]
        if tid in excluded_ids:
            rejected.append(
                {
                    "transporter_id": tid,
                    "vehicle_id": vid,
                    "stage": "exclusion_list",
                    "reasons": ["Transporter excluded (cancelled or blocked for this run)"],
                }
            )
            continue

        leg = legs_by_id[cand["leg_id"]]
        is_interstate = leg.origin.state.strip().lower() != leg.destination.state.strip().lower()

        failures: list[str] = []
        warnings: list[str] = []

        failures.extend(check_document_gate(cand, ref_time, is_interstate))
        failures.extend(check_vehicle_and_cargo(cand, req))
        road_fails, road_warns = check_road_accessibility(cand, leg, req)
        failures.extend(road_fails)
        warnings.extend(road_warns)

        fraud_fails, fraud_esc = check_interstate_and_fraud(cand, leg, req, settings, seen_phones, seen_regs)
        failures.extend(fraud_fails)
        escalation_reasons.extend(fraud_esc)

        if failures:
            rejected.append(
                {
                    "transporter_id": tid,
                    "vehicle_id": vid,
                    "stage": "stage1_hard_filter",
                    "reasons": failures,
                }
            )
        else:
            enriched = dict(cand)
            enriched["stage1_warnings"] = warnings
            if any("unconfirmed" in w.lower() for w in warnings):
                escalation_reasons.append(f"Unconfirmed rural road serviceability on {leg.leg_id}")
            passed.append(enriched)

    return passed, rejected, list(dict.fromkeys(escalation_reasons))
