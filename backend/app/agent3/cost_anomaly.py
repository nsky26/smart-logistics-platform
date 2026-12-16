"""Total landed cost normalization and anomaly/fraud detection for Node 5."""

from __future__ import annotations

from statistics import median
from typing import Any

from app.agent3.config import Agent3Settings
from app.agent3.schemas import AnomalyReport, CostBreakdown, CostComponent, ParsedQuote


ALL_COST_FIELDS = (
    "base_freight",
    "per_km_or_fixed_charge",
    "minimum_hire",
    "first_last_mile",
    "loading_unloading",
    "tolls",
    "parking",
    "waiting_detention",
    "transshipment_handling",
    "fuel_surcharge",
    "gst",
)


def normalize_cost_breakdown(
    parsed: ParsedQuote,
    candidate: dict[str, Any],
    distance_km: float,
    is_multi_leg: bool,
    settings: Agent3Settings,
) -> CostBreakdown:
    """Normalize all 11 landed-cost components and tag each as included/excluded/unknown."""
    base_amt = float(parsed.quoted_base_price_inr or 0.0)
    inclusions = {x.lower() for x in parsed.inclusions}
    exclusions = {x.lower() for x in parsed.exclusions}

    def _comp(name: str, default_amt: float = 0.0, note: str = "") -> CostComponent:
        if name in inclusions:
            return CostComponent(amount_inr=default_amt, status="included", note=note or "Included in quote")
        if name in exclusions:
            return CostComponent(amount_inr=default_amt, status="excluded", note=note or "Excluded; billed extra")
        return CostComponent(amount_inr=0.0, status="unknown", note=note or "Not specified by transporter")

    base_freight = CostComponent(
        amount_inr=round(base_amt, 2),
        status="included" if base_amt > 0 else "unknown",
        note="Quoted base freight",
    )
    per_km_or_fixed = CostComponent(
        amount_inr=0.0,
        status="included" if base_amt > 0 else "unknown",
        note=f"Covers {distance_km:.1f} km trip",
    )
    minimum_hire = _comp("minimum_hire")
    first_last_mile = _comp("first_last_mile")
    loading_unloading = _comp("loading_unloading")
    tolls = _comp("tolls")
    parking = _comp("parking")
    waiting_detention = _comp("waiting_detention")
    transshipment_handling = (
        _comp("transshipment_handling")
        if is_multi_leg
        else CostComponent(amount_inr=0.0, status="included", note="Direct trip; no transshipment")
    )
    fuel_surcharge = _comp("fuel_surcharge")

    if "gst" in inclusions:
        gst = CostComponent(amount_inr=0.0, status="included", note="GST included in quoted total")
    elif candidate.get("gstin"):
        gst_amt = round(base_amt * (settings.gst_rate_gta_rcm_pct / 100.0), 2)
        gst = CostComponent(
            amount_inr=gst_amt,
            status="excluded" if "gst" in exclusions else "unknown",
            note=f"Estimated {settings.gst_rate_gta_rcm_pct}% GTA GST",
        )
    else:
        gst = CostComponent(amount_inr=0.0, status="included", note="Unregistered informal operator (no GST)")

    breakdown = CostBreakdown(
        base_freight=base_freight,
        per_km_or_fixed_charge=per_km_or_fixed,
        minimum_hire=minimum_hire,
        first_last_mile=first_last_mile,
        loading_unloading=loading_unloading,
        tolls=tolls,
        parking=parking,
        waiting_detention=waiting_detention,
        transshipment_handling=transshipment_handling,
        fuel_surcharge=fuel_surcharge,
        gst=gst,
    )

    inc_list: list[str] = []
    exc_list: list[str] = []
    unk_list: list[str] = []
    total = 0.0

    for field in ALL_COST_FIELDS:
        comp: CostComponent = getattr(breakdown, field)
        if comp.status == "included":
            inc_list.append(field)
        elif comp.status == "excluded":
            exc_list.append(field)
        else:
            unk_list.append(field)
        total += comp.amount_inr

    breakdown.total_known_landed_cost_inr = round(total, 2)
    breakdown.included_components = inc_list
    breakdown.excluded_components = exc_list
    breakdown.unknown_components = unk_list
    return breakdown


def detect_quote_anomalies(
    parsed: ParsedQuote,
    breakdown: CostBreakdown,
    comparable_prices: list[float],
    baseline_estimate_inr: float,
    settings: Agent3Settings,
) -> AnomalyReport:
    """Detect suspiciously low/inflated quotes, missing items, or advance-payment fraud signals."""
    flags: list[str] = []
    price = float(parsed.quoted_base_price_inr or 0.0)
    ref_price = median(comparable_prices) if comparable_prices else baseline_estimate_inr

    if price <= 0:
        flags.append("missing_or_zero_price")
    elif ref_price > 0:
        ratio = price / ref_price
        if ratio < settings.anomaly_low_price_ratio:
            flags.append(
                f"suspiciously_low_quote: INR {price:.0f} is {ratio:.2f}x of benchmark INR {ref_price:.0f}"
            )
        elif ratio > settings.anomaly_high_price_ratio:
            flags.append(
                f"inflated_quote: INR {price:.0f} is {ratio:.2f}x of benchmark INR {ref_price:.0f}"
            )

    if parsed.advance_payment_pct is not None and parsed.advance_payment_pct > settings.anomaly_max_advance_pct:
        flags.append(
            f"unusual_advance_demand: {parsed.advance_payment_pct:.0f}% advance exceeds {settings.anomaly_max_advance_pct:.0f}% threshold"
        )

    if parsed.negotiation_round > 1 and not parsed.transporter_confirmed:
        flags.append("unconfirmed_revised_quote_after_negotiation")

    if len(breakdown.unknown_components) >= 5:
        flags.append(f"many_unknown_cost_components ({len(breakdown.unknown_components)})")

    if parsed.ambiguous_fields:
        flags.append(f"ambiguous_quote_fields: {', '.join(parsed.ambiguous_fields)}")

    return AnomalyReport(
        is_anomalous=bool(flags),
        flags=flags,
        requires_human_review=any(
            f.startswith(("suspiciously_low", "inflated_quote", "unusual_advance", "missing_or_zero"))
            for f in flags
        ),
    )
