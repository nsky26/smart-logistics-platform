"""The 2 LLM steps for Agent 2: Cargo Safety Evaluator & Proposal Explanation Generator."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.agent2.config import Agent2Settings, get_agent2_settings
from app.agent2.schemas import (
    ExplanationOutput,
    IncompatiblePair,
    PackedGroupCandidate,
    PendingShipment,
    SafetyEvaluationResult,
    UngroupedShipment,
)

logger = logging.getLogger("agent2.llm")


SAFETY_EVALUATOR_SYSTEM_PROMPT = """You are the Cargo Safety & Compatibility Evaluator for a rural logistics consolidation engine.
Given candidate shipment clusters with each shipment's `shipment_id`, `product_type`, and `handling_requirements`, identify any hard safety, contamination, or regulatory incompatibilities between pairs of shipments.

Rules:
1. Flag hard conflicts such as:
   - Chemicals, fertilizers, pesticides, fuel, or hazardous materials with food, grain, rice, pickles, edible oils, or animal feed.
   - Raw fish, wet/odorous cargo, or leaking liquids with textiles, handlooms, electronics, or paper/cardboard goods.
   - Fragile/crushable items stacked with heavy/sharp industrial cargo without separation.
2. Output ONLY valid JSON matching this exact schema:
   {
     "incompatible_pairs": [
       {"shipment_a": "SHP_1", "shipment_b": "SHP_2", "reason": "short reason"}
     ],
     "loading_notes": ["concise loading or stacking precaution"]
   }
3. Do NOT invent shipment IDs. Do NOT calculate distances, weights, or costs."""


EXPLANATION_GENERATOR_SYSTEM_PROMPT = """You are the Proposal & Explanation Generator for a rural logistics consolidation engine.
Given verified deterministic consolidation groups and ungrouped shipments from the optimization engine, write concise plain-English explanations for Agent 6 (Logistics Coordinator).

STRICT RULES:
1. Copy ALL IDs, weights (kg), volumes (cft), costs (INR), savings (INR), percentages, and ISO timestamps VERBATIM.
2. NEVER alter, round, or recalculate any number.
3. Output ONLY valid JSON matching this exact schema:
   {
     "group_explanations": {
       "<consolidation_id>": "1-2 sentence plain-English summary citing exact IDs, weight, vehicle tier, cost, and savings."
     },
     "ungrouped_reasons": {
       "<shipment_id>": "1 sentence plain-English reason citing exact shipment_id and deadline/recommendation."
     }
   }"""


# Deterministic cargo safety classes for reliable offline/fallback enforcement
_CHEMICAL_KEYWORDS = ("fertilizer", "pesticide", "chemical", "acid", "paint", "fuel", "diesel", "herbicide")
_FOOD_KEYWORDS = ("food", "rice", "grain", "pickle", "avakaya", "chilli", "mirchi", "snack", "paddy", "flour", "edible")
_WET_ODOR_KEYWORDS = ("fish", "meat", "seafood", "manure", "wet_hide")
_TEXTILE_KEYWORDS = ("textile", "handloom", "cotton", "garment", "cloth", "silk", "paper")


def _cargo_category(product_type: str, handling_reqs: list[str]) -> str:
    text = f"{product_type} {' '.join(handling_reqs)}".lower()
    if any(k in text for k in _CHEMICAL_KEYWORDS) or "hazmat" in text or "chemical" in text:
        return "chemical"
    if any(k in text for k in _WET_ODOR_KEYWORDS):
        return "wet_odor"
    if any(k in text for k in _FOOD_KEYWORDS) or "food_grade" in text:
        return "food"
    if any(k in text for k in _TEXTILE_KEYWORDS):
        return "textile"
    if "wooden" in text or "furniture" in text or "fragile" in text:
        return "furniture_fragile"
    return "general"


def deterministic_safety_evaluation(shipments: list[PendingShipment]) -> SafetyEvaluationResult:
    """Deterministic safety matrix fallback (also used to guarantee hard safety rules)."""
    incompatible: list[IncompatiblePair] = []
    notes: list[str] = []
    cats = {s.shipment_id: _cargo_category(s.product_type, s.handling_requirements) for s in shipments}

    for i in range(len(shipments)):
        for j in range(i + 1, len(shipments)):
            a, b = shipments[i], shipments[j]
            ca, cb = cats[a.shipment_id], cats[b.shipment_id]
            pair_cats = {ca, cb}
            if pair_cats == {"chemical", "food"}:
                incompatible.append(
                    IncompatiblePair(
                        shipment_a=a.shipment_id,
                        shipment_b=b.shipment_id,
                        reason="Hard safety conflict: chemical/fertilizer cargo cannot share a vehicle with food/agricultural consumables.",
                    )
                )
            elif pair_cats == {"chemical", "textile"} or pair_cats == {"chemical", "furniture_fragile"}:
                incompatible.append(
                    IncompatiblePair(
                        shipment_a=a.shipment_id,
                        shipment_b=b.shipment_id,
                        reason="Contamination risk: chemical/fertilizer cargo cannot be loaded with textiles or wooden/fragile goods.",
                    )
                )
            elif pair_cats == {"wet_odor", "textile"} or pair_cats == {"wet_odor", "food"}:
                incompatible.append(
                    IncompatiblePair(
                        shipment_a=a.shipment_id,
                        shipment_b=b.shipment_id,
                        reason="Contamination risk: raw fish/wet odorous cargo cannot be mixed with textiles or dry food.",
                    )
                )

    if any("fragile" in " ".join(s.handling_requirements).lower() or "wooden" in s.product_type.lower() for s in shipments):
        notes.append("Place heavy sacks/boxes on the floor; strap wooden/fragile items upright with padding.")
    if any(cats[s.shipment_id] == "food" for s in shipments):
        notes.append("Keep food-grade cargo elevated on clean tarpaulin away from moisture.")

    return SafetyEvaluationResult(incompatible_pairs=incompatible, loading_notes=notes)


def _invoke_llm_json(system_prompt: str, user_payload: dict[str, Any], settings: Agent2Settings) -> dict[str, Any] | None:
    if not settings.enable_llm:
        return None
    if not (settings.groq_api_key or settings.openai_api_key or settings.gemini_api_key):
        return None

    messages = [
        ("system", system_prompt),
        ("human", json.dumps(user_payload, ensure_ascii=False)),
    ]
    try:
        if settings.groq_api_key:
            from langchain_openai import ChatOpenAI

            llm = ChatOpenAI(
                api_key=settings.groq_api_key,
                base_url="https://api.groq.com/openai/v1",
                model=settings.llm_model or settings.groq_llm_model,
                temperature=0,
            )
            resp = llm.invoke(messages)
        elif settings.openai_api_key:
            from langchain_openai import ChatOpenAI

            llm = ChatOpenAI(
                api_key=settings.openai_api_key,
                model=settings.llm_model or "gpt-4o-mini",
                temperature=0,
            )
            resp = llm.invoke(messages)
        else:
            from langchain_google_genai import ChatGoogleGenerativeAI

            llm = ChatGoogleGenerativeAI(
                google_api_key=settings.gemini_api_key,
                model=settings.llm_model or "gemini-2.0-flash",
                temperature=0,
            )
            resp = llm.invoke(messages)

        content = str(resp.content)
        m = re.search(r"\{.*\}", content, re.DOTALL)
        if m:
            return json.loads(m.group(0))
    except Exception as exc:
        logger.warning("Agent 2 LLM call failed, using deterministic fallback: %s", exc)
    return None


def evaluate_cluster_safety_llm(
    cluster_id: str,
    shipments: list[PendingShipment],
    settings: Agent2Settings | None = None,
) -> SafetyEvaluationResult:
    """Node 3 helper: run LLM Prompt 1 and merge with hard deterministic safety rules."""
    cfg = settings or get_agent2_settings()
    det_result = deterministic_safety_evaluation(shipments)

    payload = {
        "cluster_id": cluster_id,
        "shipments": [
            {
                "shipment_id": s.shipment_id,
                "product_type": s.product_type,
                "handling_requirements": s.handling_requirements,
            }
            for s in shipments
        ],
    }
    raw = _invoke_llm_json(SAFETY_EVALUATOR_SYSTEM_PROMPT, payload, cfg)
    if not raw:
        return det_result

    try:
        llm_res = SafetyEvaluationResult(**raw)
    except Exception:
        return det_result

    # Merge deterministic hard pairs with any additional LLM-detected pairs
    valid_ids = {s.shipment_id for s in shipments}
    seen = {tuple(sorted((p.shipment_a, p.shipment_b))) for p in det_result.incompatible_pairs}
    merged_pairs = list(det_result.incompatible_pairs)
    for pair in llm_res.incompatible_pairs:
        if pair.shipment_a in valid_ids and pair.shipment_b in valid_ids and pair.shipment_a != pair.shipment_b:
            key = tuple(sorted((pair.shipment_a, pair.shipment_b)))
            if key not in seen:
                seen.add(key)
                merged_pairs.append(pair)

    merged_notes = list(dict.fromkeys([*det_result.loading_notes, *llm_res.loading_notes]))
    return SafetyEvaluationResult(incompatible_pairs=merged_pairs, loading_notes=merged_notes)


def deterministic_explanations(
    groups: list[PackedGroupCandidate],
    ungrouped: list[UngroupedShipment],
) -> ExplanationOutput:
    group_exp: dict[str, str] = {}
    for g in groups:
        ids_str = ", ".join(g.shipment_ids)
        wait_part = (
            f" Recommendation: {g.dispatch_recommendation} (wait until {g.wait_until_iso})."
            if g.wait_until_iso
            else f" Recommendation: {g.dispatch_recommendation}."
        )
        group_exp[g.consolidation_id] = (
            f"Group {g.consolidation_id} consolidates {len(g.shipment_ids)} shipments ({ids_str}) "
            f"along {g.corridor_label} using {g.vehicle_tier} "
            f"({g.total_weight_kg} kg / {g.vehicle_capacity_kg} kg, {g.weight_utilization_pct}% weight utilization). "
            f"Estimated shared cost is INR {g.estimated_shared_cost} vs INR {g.estimated_separate_cost} separate, "
            f"saving INR {g.estimated_savings}.{wait_part}"
        )

    ungrouped_exp: dict[str, str] = {}
    for u in ungrouped:
        wait_part = f" (wait until {u.wait_until_iso})" if u.wait_until_iso else ""
        ungrouped_exp[u.shipment_id] = (
            f"Shipment {u.shipment_id} ({u.product_type}, {u.weight_kg} kg, priority={u.priority}, "
            f"deadline={u.latest_delivery_iso}) could not be consolidated ({u.reason_code}); "
            f"recommendation: {u.dispatch_recommendation}{wait_part}."
        )

    return ExplanationOutput(group_explanations=group_exp, ungrouped_reasons=ungrouped_exp)


def generate_proposals_llm(
    groups: list[PackedGroupCandidate],
    ungrouped: list[UngroupedShipment],
    settings: Agent2Settings | None = None,
) -> ExplanationOutput:
    """Node 6 helper: run LLM Prompt 2 with strict verbatim verification and fallback."""
    cfg = settings or get_agent2_settings()
    fallback = deterministic_explanations(groups, ungrouped)

    if not groups and not ungrouped:
        return fallback

    payload = {
        "consolidated_groups": [g.model_dump() for g in groups],
        "ungrouped_shipments": [u.model_dump() for u in ungrouped],
    }
    raw = _invoke_llm_json(EXPLANATION_GENERATOR_SYSTEM_PROMPT, payload, cfg)
    if not raw:
        return fallback

    try:
        llm_out = ExplanationOutput(**raw)
    except Exception:
        return fallback

    # Verify verbatim preservation of key IDs and numbers; fall back per-item if LLM altered anything
    verified_groups: dict[str, str] = {}
    for g in groups:
        text = llm_out.group_explanations.get(g.consolidation_id, "")
        required_tokens = [
            g.consolidation_id,
            str(g.total_weight_kg).rstrip("0").rstrip(".") if g.total_weight_kg.is_integer() else str(g.total_weight_kg),
            str(g.estimated_savings).rstrip("0").rstrip(".") if g.estimated_savings.is_integer() else str(g.estimated_savings),
            *g.shipment_ids,
        ]
        if text and all(tok in text for tok in required_tokens):
            verified_groups[g.consolidation_id] = text
        else:
            verified_groups[g.consolidation_id] = fallback.group_explanations[g.consolidation_id]

    verified_ungrouped: dict[str, str] = {}
    for u in ungrouped:
        text = llm_out.ungrouped_reasons.get(u.shipment_id, "")
        if text and u.shipment_id in text and u.dispatch_recommendation in text:
            verified_ungrouped[u.shipment_id] = text
        else:
            verified_ungrouped[u.shipment_id] = fallback.ungrouped_reasons[u.shipment_id]

    return ExplanationOutput(
        group_explanations=verified_groups,
        ungrouped_reasons=verified_ungrouped,
    )
