"""Node 7: Targeted LLM Route Trade-Off & Uncertainty Explainer."""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

from app.agent4.config import Agent4Settings, get_agent4_settings

logger = logging.getLogger("agent4.llm")


ROUTE_EXPLAINER_SYSTEM_PROMPT = """You are the Route Trade-Off & Uncertainty Explainer for Agent 4 (Route Optimisation) in an Indian rural & semi-urban logistics platform.
Given deterministic route alternatives, road/seasonal compliance findings, and any infeasibility or exception details, write a concise plain-English summary for Agent 5 and Agent 6.
STRICT RULES:
1. Copy ALL distances (km), driving/operational/total durations (min), ETAs, stop sequences, fuel estimates, toll amounts, and status flags (requires_local_confirmation, data_freshness, location_status, toll_inclusion_status) VERBATIM.
2. NEVER alter, round, or invent any numbers or road conditions.
3. Clearly compare the recommended route against alternatives (e.g., safer highway/paved route vs shorter narrow rural road; toll vs toll-free) and list all warnings/uncertainties.
4. Return plain text (2-5 concise sentences)."""


def _invoke_llm(user_prompt: str, settings: Agent4Settings) -> Optional[str]:
    if not settings.enable_llm or (
        not settings.groq_api_key and not settings.openai_api_key and not settings.gemini_api_key
    ):
        return None
    full_prompt = f"{ROUTE_EXPLAINER_SYSTEM_PROMPT}\n\n{user_prompt}"
    try:
        if settings.groq_api_key:
            from langchain_openai import ChatOpenAI

            llm = ChatOpenAI(
                api_key=settings.groq_api_key,
                base_url="https://api.groq.com/openai/v1",
                model=settings.llm_model or settings.groq_llm_model,
                temperature=0,
            )
            return str(llm.invoke(full_prompt).content).strip()
        if settings.openai_api_key:
            from langchain_openai import ChatOpenAI

            llm = ChatOpenAI(
                api_key=settings.openai_api_key,
                model=settings.llm_model or "gpt-4o-mini",
                temperature=0,
            )
            return str(llm.invoke(full_prompt).content).strip()

        from langchain_google_genai import ChatGoogleGenerativeAI

        llm = ChatGoogleGenerativeAI(
            google_api_key=settings.gemini_api_key,
            model=settings.llm_model or "gemini-2.0-flash",
            temperature=0,
        )
        return str(llm.invoke(full_prompt).content).strip()
    except Exception as exc:
        logger.warning("Agent 4 LLM explainer fallback triggered: %s", exc)
        return None


def generate_route_explanation(
    status: str,
    recommended: Optional[dict[str, Any]],
    alternatives: list[dict[str, Any]],
    warnings: list[str],
    infeasibility: Optional[dict[str, Any]] = None,
    disambiguation: Optional[list[dict[str, Any]]] = None,
    replacement_request: Optional[dict[str, Any]] = None,
    settings: Optional[Agent4Settings] = None,
) -> str:
    """Generate verbatim-accurate route explanation with deterministic fallback."""
    cfg = settings or get_agent4_settings()

    if status == "disambiguation_required" and disambiguation:
        locs = ", ".join(d["query_text"] for d in disambiguation)
        return (
            f"Route optimization halted for location disambiguation ({locs}). "
            "Never selecting arbitrary coordinates; awaiting exact district/mandal selection or GPS pin."
        )

    if status == "infeasible" and infeasibility:
        alts = "; ".join(a["description"] for a in infeasibility.get("alternatives", []))
        return (
            f"Infeasible route: {infeasibility.get('exact_reason', '')} "
            f"Structured alternatives: {alts}"
        )

    payload = {
        "status": status,
        "recommended": recommended,
        "alternatives_count": len(alternatives),
        "warnings": warnings,
        "replacement_vehicle_request": replacement_request,
    }
    llm_text = _invoke_llm(json.dumps(payload, default=str), cfg)
    if llm_text:
        return llm_text

    # Deterministic verbatim fallback
    if not recommended:
        return f"Route status: {status}. Warnings: {'; '.join(warnings) if warnings else 'none'}."

    stop_names = " -> ".join(s["location_name"] for s in recommended.get("stops", []))
    fuel = recommended.get("fuel_estimate", {})
    toll = recommended.get("toll_estimate", {})
    parts = [
        f"Recommended strategy '{recommended['strategy']}' ({stop_names}): "
        f"{recommended['total_distance_km']} km, driving {recommended['estimated_driving_minutes']} min + "
        f"operational {recommended['estimated_operational_minutes']} min = {recommended['estimated_total_minutes']} min total.",
        f"Fuel (estimated): {fuel.get('estimated_liters_or_kg')} units / INR {fuel.get('estimated_fuel_cost_inr')}. "
        f"Toll ({toll.get('toll_inclusion_status')}): INR {toll.get('estimated_toll_inr')}.",
        f"Data freshness: {recommended.get('data_freshness')}; requires_local_confirmation={recommended.get('requires_local_confirmation')}.",
    ]
    if len(alternatives) > 1:
        other_summaries = [
            f"{a['strategy']} ({a['total_distance_km']} km, {a['estimated_total_minutes']} min)"
            for a in alternatives[1:]
        ]
        parts.append(f"Other alternatives evaluated: {', '.join(other_summaries)}.")
    if warnings:
        parts.append(f"Warnings: {'; '.join(warnings)}.")
    if replacement_request:
        parts.append(
            f"Breakdown diversion to {replacement_request['diversion_hub_name']}; "
            f"replacement vehicle requested from Agent 3 for {replacement_request['remaining_weight_kg']} kg."
        )
    return " ".join(parts)
