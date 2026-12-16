"""Deterministic Commercial & Delivery Cost Optimizer for Agent 5."""

from __future__ import annotations

import uuid
from typing import Optional

from app.agent4.schemas import RouteAlternative
from app.agent5.config import Agent5Settings, get_agent5_settings
from app.agent5.schemas import (
    CommercialOption,
    CostOptimizationRequest,
    LandedCostItemized,
    TransporterQuoteInput,
)


def compute_landed_cost(
    quote: TransporterQuoteInput,
    route_alt: Optional[RouteAlternative],
    settings: Optional[Agent5Settings] = None,
) -> tuple[LandedCostItemized, list[str]]:
    """Deterministically compute total landed cost without fabricating unknown components."""
    cfg = settings or get_agent5_settings()
    unknown_components: list[str] = []
    warnings: list[str] = []

    base_freight = float(quote.quoted_base_price_inr)
    fuel_inr = 0.0
    toll_inr = 0.0
    parking_inr = 0.0
    risk_buffer = 0.0

    if route_alt is not None:
        if route_alt.fuel_estimate.estimated_fuel_cost_inr is not None:
            # Fuel is typically included in freight quote unless itemized separately,
            # so we track it as informational unless quote excludes it; keep 0.0 in landed sum if base_freight covers it,
            # or add parking/tolls if excluded.
            fuel_inr = float(route_alt.fuel_estimate.estimated_fuel_cost_inr)
        else:
            unknown_components.append("fuel_estimate")

        if quote.toll_inclusion_status == "excluded":
            if route_alt.toll_estimate.estimated_toll_inr is not None:
                toll_inr = float(route_alt.toll_estimate.estimated_toll_inr)
            else:
                unknown_components.append("tolls")
                warnings.append(f"Quote {quote.quote_id} excludes tolls and route toll amount is unknown.")
        elif quote.toll_inclusion_status == "unknown":
            unknown_components.append("toll_inclusion_terms")
            warnings.append(f"Quote {quote.quote_id} has unknown toll inclusion terms.")

        if not quote.loading_included:
            unknown_components.append("loading_unloading")
            warnings.append(f"Quote {quote.quote_id} excludes loading/unloading charges; verify separately.")

        parking_inr = float(route_alt.toll_estimate.estimated_parking_entry_inr)
        if route_alt.requires_local_confirmation:
            risk_buffer = round(base_freight * cfg.local_confirmation_risk_buffer_pct, 2)
            warnings.append("Added 5% contingency buffer for unverified local road confirmation.")

    subtotal = base_freight + toll_inr + parking_inr + risk_buffer
    gst_rate = quote.gst_pct if quote.gst_pct is not None else cfg.default_gst_pct
    gst_inr = round(subtotal * (gst_rate / 100.0), 2)
    total_landed = round(subtotal + gst_inr, 2)

    return (
        LandedCostItemized(
            base_freight_inr=round(base_freight, 2),
            fuel_estimate_inr=round(fuel_inr, 2),
            toll_estimate_inr=round(toll_inr, 2),
            parking_and_entry_inr=round(parking_inr, 2),
            risk_buffer_inr=round(risk_buffer, 2),
            gst_inr=gst_inr,
            total_landed_cost_inr=total_landed,
            unknown_cost_components=unknown_components,
        ),
        warnings,
    )


def rank_commercial_options(
    request: CostOptimizationRequest,
    settings: Optional[Agent5Settings] = None,
) -> list[CommercialOption]:
    """Evaluate every (quote, route_alternative) pair and rank by total cost, SLA, safety, and fuel."""
    cfg = settings or get_agent5_settings()
    alternatives: list[Optional[RouteAlternative]] = (
        list(request.route_alternatives) if request.route_alternatives else [None]
    )

    raw_candidates: list[dict] = []
    for q in request.quotes:
        for alt in alternatives:
            cost_itemized, warn_list = compute_landed_cost(q, alt, settings=cfg)
            total_min = alt.estimated_total_minutes if alt else 120.0
            total_km = alt.total_distance_km if alt else 0.0
            sla_ok = (
                total_min <= request.sla_deadline_minutes
                if request.sla_deadline_minutes is not None
                else True
            )
            budget_ok = (
                cost_itemized.total_landed_cost_inr <= request.target_budget_inr
                if request.target_budget_inr is not None
                else True
            )
            if not sla_ok:
                warn_list.append(
                    f"Estimated duration ({total_min} min) exceeds SLA deadline ({request.sla_deadline_minutes} min)."
                )
            if not budget_ok:
                warn_list.append(
                    f"Landed cost (INR {cost_itemized.total_landed_cost_inr}) exceeds target budget (INR {request.target_budget_inr})."
                )

            safety_score = 0.95
            if alt is not None:
                if alt.strategy == "best_road_accessibility":
                    safety_score = 1.0
                elif alt.requires_local_confirmation:
                    safety_score = 0.70

            raw_candidates.append(
                {
                    "quote": q,
                    "alt": alt,
                    "cost": cost_itemized,
                    "warnings": warn_list,
                    "total_min": total_min,
                    "total_km": total_km,
                    "sla_ok": sla_ok,
                    "budget_ok": budget_ok,
                    "safety_score": safety_score,
                }
            )

    if not raw_candidates:
        return []

    max_cost = max(c["cost"].total_landed_cost_inr for c in raw_candidates) or 1.0
    min_cost = min(c["cost"].total_landed_cost_inr for c in raw_candidates)
    cost_span = max(max_cost - min_cost, 1.0)

    scored: list[CommercialOption] = []
    for c in raw_candidates:
        q: TransporterQuoteInput = c["quote"]
        alt: Optional[RouteAlternative] = c["alt"]
        cost_norm = 1.0 - ((c["cost"].total_landed_cost_inr - min_cost) / cost_span) * 0.6
        sla_score = 1.0 if c["sla_ok"] else 0.25
        rel_score = q.reliability_score
        fuel_score = 1.0 - min(0.5, (c["cost"].fuel_estimate_inr / max(max_cost, 1.0)))

        composite = round(
            cfg.weight_total_cost * cost_norm
            + cfg.weight_sla_reliability * (0.5 * sla_score + 0.5 * rel_score)
            + cfg.weight_route_safety * c["safety_score"]
            + cfg.weight_fuel_efficiency * fuel_score,
            4,
        )

        scored.append(
            CommercialOption(
                option_id=f"OPT_{uuid.uuid4().hex[:8].upper()}",
                rank=0,
                quote_id=q.quote_id,
                transporter_id=q.transporter_id,
                transporter_name=q.transporter_name,
                vehicle_id=q.vehicle_id,
                vehicle_type=q.vehicle_type,
                route_alternative_id=alt.alternative_id if alt else "DIRECT_NO_ALT",
                strategy=alt.strategy if alt else "direct",
                total_distance_km=c["total_km"],
                estimated_total_minutes=c["total_min"],
                sla_compliant=c["sla_ok"],
                within_budget=c["budget_ok"],
                cost_breakdown=c["cost"],
                composite_score=min(1.0, max(0.0, composite)),
                warnings=list(dict.fromkeys(c["warnings"])),
            )
        )

    scored.sort(
        key=lambda o: (not o.sla_compliant, not o.within_budget, -o.composite_score, o.cost_breakdown.total_landed_cost_inr)
    )
    for idx, opt in enumerate(scored, start=1):
        opt.rank = idx

    return scored
