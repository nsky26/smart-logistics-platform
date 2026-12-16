"""Stage 2: Deterministic reliability scoring, cold-start handling, and ranking."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.agent3.config import Agent3Settings
from app.agent3.schemas import (
    AnomalyReport,
    CostBreakdown,
    LegShortlist,
    RankedTransporterOption,
    RouteLeg,
)


def _parse_iso(dt_str: str | None) -> datetime | None:
    if not dt_str:
        return None
    dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def compute_reliability_score(
    reliability: dict[str, Any],
    settings: Agent3Settings,
) -> tuple[str, float]:
    """Return (history_status, score_0_to_1).

    Cold-start rule: never penalize new transporters lacking history; assign
    `insufficient_history` with neutral baseline score.
    """
    completed = int(reliability.get("completed_trips", 0))
    status = reliability.get("history_status", "insufficient_history")
    if status == "insufficient_history" or completed < settings.min_trips_for_history:
        return "insufficient_history", settings.cold_start_baseline_score

    otp = float(reliability.get("on_time_pickup_rate", 0.0))
    otd = float(reliability.get("on_time_delivery_rate", 0.0))
    comp = float(reliability.get("completion_rate", 0.0))
    cancel = float(reliability.get("cancellation_rate", 0.0))
    complaints = int(reliability.get("damage_complaint_count", 0))
    resp_min = float(reliability.get("avg_response_minutes", 15.0))

    resp_score = max(0.0, min(1.0, 1.0 - (resp_min / 120.0)))
    complaint_penalty = min(0.3, complaints * 0.05)

    raw = (
        0.25 * otp
        + 0.25 * otd
        + 0.25 * comp
        + 0.15 * (1.0 - cancel)
        + 0.10 * resp_score
        - complaint_penalty
    )
    return "established", round(max(0.0, min(1.0, raw)), 4)


def rank_leg_candidates(
    leg: RouteLeg,
    items: list[dict[str, Any]],
    deadline_iso: str,
    peak_season: bool,
    settings: Agent3Settings,
) -> LegShortlist:
    """Rank verified, quoted candidates for a single leg into primary + backups."""
    if not items:
        return LegShortlist(leg=leg, primary=None, backups=[], no_verified_option=True)

    costs = [max(1.0, float(x["total_landed_cost_inr"])) for x in items]
    min_cost = min(costs)
    max_cost = max(costs)
    deadline_dt = _parse_iso(deadline_iso)

    scored: list[RankedTransporterOption] = []
    for item in items:
        cand = item["candidate"]
        parsed = item["parsed_quote"]
        breakdown = CostBreakdown(**item["cost_breakdown"])
        anomaly = AnomalyReport(**item["anomaly_report"])
        total_cost = float(item["total_landed_cost_inr"])

        if max_cost == min_cost:
            cost_score = 1.0
        else:
            cost_score = 1.0 - ((total_cost - min_cost) / (max_cost - min_cost)) * 0.7

        eta_dt = _parse_iso(parsed.get("pickup_eta_iso"))
        if eta_dt and deadline_dt:
            hours_before = (deadline_dt - eta_dt).total_seconds() / 3600.0
            eta_score = 1.0 if hours_before >= 6.0 else max(0.2, min(1.0, hours_before / 6.0))
        else:
            eta_score = 0.6

        hist_status, rel_score = compute_reliability_score(cand.get("reliability", {}), settings)

        pod_caps = set(cand.get("pod_capabilities", []))
        pod_score = min(1.0, 0.4 + 0.2 * len(pod_caps))

        seasonal_score = 0.9 if (not peak_season or cand.get("matched_via_backhaul")) else 0.7

        composite = (
            settings.weight_cost * cost_score
            + settings.weight_eta * eta_score
            + settings.weight_reliability * rel_score
            + settings.weight_pod_capability * pod_score
            + settings.weight_seasonal_fit * seasonal_score
        )
        if anomaly.requires_human_review:
            composite *= 0.85

        warnings = list(cand.get("stage1_warnings", []))
        if anomaly.flags:
            warnings.extend(anomaly.flags)
        if hist_status == "insufficient_history":
            warnings.append("New transporter (insufficient_history); scored with neutral baseline.")

        scored.append(
            RankedTransporterOption(
                rank=1,
                role="primary",
                leg_id=leg.leg_id,
                transporter_id=cand["transporter_id"],
                transporter_name=cand["transporter_name"],
                operator_type=cand["operator_type"],
                source_connector=cand["source_connector"],
                vehicle_id=cand["vehicle_id"],
                vehicle_type=cand["vehicle_type"],
                body_type=cand["body_type"],
                registration_number=cand["registration_number"],
                is_backhaul=bool(cand.get("matched_via_backhaul")),
                verification_status=cand["verification_status"],
                history_status=hist_status,  # type: ignore[arg-type]
                reliability_score=rel_score,
                composite_score=round(composite, 4),
                pickup_eta_iso=parsed.get("pickup_eta_iso"),
                quote_id=item["quote_id"],
                quote_valid_until_iso=parsed["valid_until_iso"],
                cost_breakdown=breakdown,
                total_landed_cost_inr=round(total_cost, 2),
                pod_capabilities=list(pod_caps),
                anomaly_report=anomaly,
                warnings=list(dict.fromkeys(warnings)),
            )
        )

    scored.sort(key=lambda o: (-o.composite_score, o.total_landed_cost_inr))
    for idx, opt in enumerate(scored):
        opt.rank = idx + 1
        opt.role = "primary" if idx == 0 else "backup"

    return LegShortlist(
        leg=leg,
        primary=scored[0],
        backups=scored[1:4],
        no_verified_option=False,
    )
