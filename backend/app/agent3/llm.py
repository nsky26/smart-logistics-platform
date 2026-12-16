"""Targeted LLM nodes for Agent 3: Regional Quote Parser & Explainable Recommendation Writer."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from app.agent3.config import Agent3Settings, get_agent3_settings
from app.agent3.schemas import EscalationTicket, LegShortlist, ParsedQuote, RankedTransporterOption

logger = logging.getLogger("agent3.llm")


QUOTE_PARSER_SYSTEM_PROMPT = """You are a Regional-Language Logistics Quote Parser for rural and semi-urban India.
Convert the transporter's text or STT voice transcript (English, Telugu, Hindi, Tamil, Kannada, Tenglish, Hinglish) into ONLY valid JSON:
{
  "vehicle_type_mentioned": "tata_ace|mini_truck|pickup_lcv|eicher_14ft|hgv_truck|null",
  "pickup_eta_hours_from_now": 2.0,
  "quoted_base_price_inr": 1500.0,
  "advance_payment_pct": 20.0,
  "payment_terms": "string",
  "cancellation_terms": "string",
  "inclusions": ["loading_unloading", "tolls", "fuel_surcharge"],
  "exclusions": ["tolls", "loading_unloading"],
  "ambiguous_fields": ["list any missing critical fields like price or pickup_eta"],
  "clarification_message": "short confirmation message in transporter's preferred_language if ambiguous, else null"
}
Never fabricate prices. If a price is not stated, set quoted_base_price_inr to null."""


EXPLANATION_WRITER_SYSTEM_PROMPT = """You are the Explainable Recommendation & Escalation Writer for Agent 3 (Transporter Discovery).
Given verified, ranked transporter shortlists and escalation triggers, write concise plain-English explanations for Agent 6.
STRICT RULES:
1. NEVER alter, round, or invent any numbers, IDs, verification statuses, or ISO timestamps.
2. Explicitly state why each option was chosen, any cost exclusions, unknown/unverified conditions, and warnings.
3. Return ONLY valid JSON:
{
  "option_explanations": {"<quote_id>": "1-3 sentence explanation"},
  "escalation_summary": "concise operator summary if escalation_required is true, else empty string"
}"""


def _invoke_llm(system_prompt: str, user_prompt: str, settings: Agent3Settings) -> Optional[dict[str, Any]]:
    if not settings.enable_llm or (
        not settings.groq_api_key and not settings.openai_api_key and not settings.gemini_api_key
    ):
        return None
    full_prompt = f"{system_prompt}\n\n{user_prompt}"
    try:
        if settings.groq_api_key:
            from langchain_openai import ChatOpenAI

            llm = ChatOpenAI(
                api_key=settings.groq_api_key,
                base_url="https://api.groq.com/openai/v1",
                model=settings.llm_model or settings.groq_llm_model,
                temperature=0,
            )
            content = str(llm.invoke(full_prompt).content)
        elif settings.openai_api_key:
            from langchain_openai import ChatOpenAI

            llm = ChatOpenAI(
                api_key=settings.openai_api_key,
                model=settings.llm_model or "gpt-4o-mini",
                temperature=0,
            )
            content = str(llm.invoke(full_prompt).content)
        else:
            from langchain_google_genai import ChatGoogleGenerativeAI

            llm = ChatGoogleGenerativeAI(
                google_api_key=settings.gemini_api_key,
                model=settings.llm_model or "gemini-2.0-flash",
                temperature=0,
            )
            content = str(llm.invoke(full_prompt).content)

        match = re.search(r"\{.*\}", content, re.DOTALL)
        if match:
            return json.loads(match.group(0))
    except Exception as exc:
        logger.warning("Agent 3 LLM fallback triggered: %s", exc)
    return None


def _clarification_template(lang: str, ambiguous: list[str]) -> str:
    missing_str = ", ".join(ambiguous)
    if lang == "te":
        return f"దయచేసి {missing_str} వివరాలను స్పష్టంగా పంపగలరు (ధర, లోడింగ్/టోల్ వివరాలు)."
    if lang == "hi":
        return f"कृपया {missing_str} की स्पष्ट जानकारी भेजें (किराया, लोडिंग और टोल विवरण)।"
    if lang == "ta":
        return f"தயவுசெய்து {missing_str} விவரங்களைத் தெளிவாக அனுப்பவும்."
    if lang == "kn":
        return f"ದಯವಿಟ್ಟು {missing_str} ವಿವರಗಳನ್ನು ಸ್ಪಷ್ಟವಾಗಿ ಕಳುಹಿಸಿ."
    return f"Please confirm {missing_str} (total freight, loading/unloading, and toll terms)."


def deterministic_parse_quote(
    raw_text: str,
    preferred_language: str,
    ref_time: datetime,
) -> dict[str, Any]:
    """Multilingual (English/Telugu/Hindi/Tamil/Kannada/Tenglish/Hinglish) quote parser."""
    text = raw_text or ""
    lower = text.lower()

    # Price extraction: "1800", "rs 1800", "₹2,400", "1800/-", "1800 rupees", "1800 rupayalu"
    price: Optional[float] = None
    price_patterns = [
        r"(?:₹|\brs\.?|\binr)\s*(\d[\d,]*(?:\.\d+)?)",
        r"(\d[\d,]*(?:\.\d+)?)\s*(?:/-|rupees|rupayalu|rupai|\brs\.?|\binr|కి|కు)",
    ]
    for pat in price_patterns:
        m = re.search(pat, lower)
        if m:
            price = float(m.group(1).replace(",", ""))
            break
    if price is None:
        m_num = re.search(r"\b(\d{3,6})\b", lower)
        if m_num:
            price = float(m_num.group(1))

    # Vehicle type extraction
    vehicle_type = None
    veh_map = [
        (("tata ace", "ace", "chota hathi"), "tata_ace"),
        (("mini truck", "mini-truck", "bolero", "dost"), "mini_truck"),
        (("auto", "ape"), "auto_cargo"),
        (("eicher 14", "14ft", "eicher"), "eicher_14ft"),
        (("19ft", "eicher 19"), "eicher_19ft"),
        (("hgv", "lorry", "10 tyre", "taurus"), "hgv_truck"),
        (("reefer", "refrigerated", "cold"), "reefer_van"),
    ]
    for kws, vtype in veh_map:
        if any(k in lower for k in kws):
            vehicle_type = vtype
            break

    # ETA extraction
    eta_hours: Optional[float] = None
    m_hrs = re.search(r"(\d+(?:\.\d+)?)\s*(?:hrs?|hours?|ganta|gantallo|ghante|mani)", lower)
    if m_hrs:
        eta_hours = float(m_hrs.group(1))
    elif any(w in lower for w in ("repu morning", "tomorrow morning", "kal subah", "repu udayam")):
        eta_hours = 14.0
    elif any(w in lower for w in ("repu", "tomorrow", "kal", "nalai", "nale")):
        eta_hours = 18.0
    elif any(w in lower for w in ("ippude", "abhi", "immediately", "ready", "now", "1 hour")):
        eta_hours = 1.5

    eta_iso = (ref_time + timedelta(hours=eta_hours)).isoformat() if eta_hours is not None else None

    # Inclusions / exclusions
    inclusions: list[str] = []
    exclusions: list[str] = []
    if any(w in lower for w in ("loading included", "hamali included", "loading kalipi", "loading ke saath")):
        inclusions.append("loading_unloading")
    elif any(w in lower for w in ("loading extra", "hamali extra", "loading separate", "loading alag", "loading veru", "loading meede")):
        exclusions.append("loading_unloading")

    if any(w in lower for w in ("toll included", "tolls included", "toll kalipi")):
        inclusions.append("tolls")
    elif any(w in lower for w in ("toll extra", "tolls extra", "toll alag", "toll meede", "toll separate")):
        exclusions.append("tolls")

    if any(w in lower for w in ("diesel included", "fuel included", "all inclusive")):
        inclusions.append("fuel_surcharge")

    # Advance %
    adv_pct: Optional[float] = None
    m_adv = re.search(r"(\d{1,3})\s*%\s*(?:advance|mundu|pehle)", lower)
    if m_adv:
        adv_pct = float(m_adv.group(1))

    ambiguous: list[str] = []
    if price is None:
        ambiguous.append("quoted_base_price_inr")
    if eta_iso is None:
        ambiguous.append("pickup_eta")

    clar_msg = _clarification_template(preferred_language, ambiguous) if ambiguous else None

    return {
        "vehicle_type_mentioned": vehicle_type,
        "pickup_eta_iso": eta_iso,
        "quoted_base_price_inr": price,
        "advance_payment_pct": adv_pct,
        "payment_terms": f"{int(adv_pct)}% advance" if adv_pct is not None else "on_delivery_or_standard",
        "cancellation_terms": "standard",
        "inclusions": inclusions,
        "exclusions": exclusions,
        "ambiguous_fields": ambiguous,
        "clarification_message": clar_msg,
    }


def parse_regional_quote(
    raw_quote: dict[str, Any],
    preferred_language: str,
    ref_time: datetime,
    valid_until_iso: str,
    settings: Agent3Settings | None = None,
) -> ParsedQuote:
    """Node 4: Parse raw text/voice/structured quote into ParsedQuote."""
    cfg = settings or get_agent3_settings()
    structured = raw_quote.get("structured_quote")
    if structured:
        return ParsedQuote(
            transporter_id=raw_quote["transporter_id"],
            vehicle_id=raw_quote.get("vehicle_id"),
            leg_id=raw_quote.get("leg_id", "LEG_1"),
            vehicle_type_mentioned=structured.get("vehicle_type_mentioned"),
            pickup_eta_iso=structured.get("pickup_eta_iso"),
            quoted_base_price_inr=structured.get("quoted_base_price_inr"),
            advance_payment_pct=structured.get("advance_payment_pct"),
            payment_terms=structured.get("payment_terms", "standard"),
            cancellation_terms=structured.get("cancellation_terms", "standard"),
            inclusions=list(structured.get("inclusions", [])),
            exclusions=list(structured.get("exclusions", [])),
            ambiguous_fields=list(structured.get("ambiguous_fields", [])),
            clarification_message=structured.get("clarification_message"),
            preferred_language=preferred_language,
            negotiation_round=int(raw_quote.get("negotiation_round", 1)),
            transporter_confirmed=bool(raw_quote.get("transporter_confirmed", True)),
            valid_until_iso=raw_quote.get("valid_until_iso") or valid_until_iso,
        )

    raw_text = raw_quote.get("raw_text", "")
    lang = raw_quote.get("language") or preferred_language
    llm_res = _invoke_llm(
        QUOTE_PARSER_SYSTEM_PROMPT,
        f"Preferred language: {lang}\nTranscript/Reply: {raw_text}",
        cfg,
    )
    if llm_res and isinstance(llm_res, dict):
        hrs = llm_res.get("pickup_eta_hours_from_now")
        eta_iso = (ref_time + timedelta(hours=float(hrs))).isoformat() if hrs is not None else None
        amb = list(llm_res.get("ambiguous_fields", []))
        return ParsedQuote(
            transporter_id=raw_quote["transporter_id"],
            vehicle_id=raw_quote.get("vehicle_id"),
            leg_id=raw_quote.get("leg_id", "LEG_1"),
            vehicle_type_mentioned=llm_res.get("vehicle_type_mentioned"),
            pickup_eta_iso=eta_iso,
            quoted_base_price_inr=llm_res.get("quoted_base_price_inr"),
            advance_payment_pct=llm_res.get("advance_payment_pct"),
            payment_terms=llm_res.get("payment_terms", "unknown"),
            cancellation_terms=llm_res.get("cancellation_terms", "unknown"),
            inclusions=list(llm_res.get("inclusions", [])),
            exclusions=list(llm_res.get("exclusions", [])),
            ambiguous_fields=amb,
            clarification_message=llm_res.get("clarification_message"),
            preferred_language=lang,
            negotiation_round=int(raw_quote.get("negotiation_round", 1)),
            transporter_confirmed=bool(raw_quote.get("transporter_confirmed", True)),
            valid_until_iso=raw_quote.get("valid_until_iso") or valid_until_iso,
        )

    parsed_dict = deterministic_parse_quote(raw_text, lang, ref_time)
    return ParsedQuote(
        transporter_id=raw_quote["transporter_id"],
        vehicle_id=raw_quote.get("vehicle_id"),
        leg_id=raw_quote.get("leg_id", "LEG_1"),
        preferred_language=lang,
        negotiation_round=int(raw_quote.get("negotiation_round", 1)),
        transporter_confirmed=bool(raw_quote.get("transporter_confirmed", True)),
        valid_until_iso=raw_quote.get("valid_until_iso") or valid_until_iso,
        **parsed_dict,
    )


def _deterministic_option_explanation(opt: RankedTransporterOption) -> str:
    exc = ", ".join(opt.cost_breakdown.excluded_components) or "none"
    unk = ", ".join(opt.cost_breakdown.unknown_components) or "none"
    warn_txt = "; ".join(opt.warnings) if opt.warnings else "none"
    return (
        f"Selected as {opt.role} (rank {opt.rank}) for {opt.leg_id}: {opt.transporter_name} "
        f"({opt.transporter_id}, {opt.vehicle_type} {opt.registration_number}, verification={opt.verification_status}, "
        f"history={opt.history_status}, reliability={opt.reliability_score}, composite_score={opt.composite_score}). "
        f"Total known landed cost: INR {opt.total_landed_cost_inr} (quote {opt.quote_id}, valid until {opt.quote_valid_until_iso}). "
        f"Excluded components: {exc}. Unknown/unverified components: {unk}. Warnings: {warn_txt}."
    )


def generate_explanations_and_escalation(
    shortlists: list[LegShortlist],
    escalation_reasons: list[str],
    clarification_questions: list[str],
    settings: Agent3Settings | None = None,
) -> tuple[list[LegShortlist], EscalationTicket]:
    """Node 7: Write plain-English explanations (without altering numbers/IDs) & escalation ticket."""
    cfg = settings or get_agent3_settings()
    all_options: list[RankedTransporterOption] = []
    for sl in shortlists:
        if sl.primary:
            all_options.append(sl.primary)
        all_options.extend(sl.backups)

    escalation_required = bool(escalation_reasons)
    llm_out = None
    if all_options or escalation_required:
        payload_for_llm = {
            "options": [
                {
                    "quote_id": o.quote_id,
                    "role": o.role,
                    "leg_id": o.leg_id,
                    "transporter_id": o.transporter_id,
                    "transporter_name": o.transporter_name,
                    "vehicle_type": o.vehicle_type,
                    "registration_number": o.registration_number,
                    "verification_status": o.verification_status,
                    "history_status": o.history_status,
                    "reliability_score": o.reliability_score,
                    "composite_score": o.composite_score,
                    "total_landed_cost_inr": o.total_landed_cost_inr,
                    "quote_valid_until_iso": o.quote_valid_until_iso,
                    "excluded_components": o.cost_breakdown.excluded_components,
                    "unknown_components": o.cost_breakdown.unknown_components,
                    "warnings": o.warnings,
                }
                for o in all_options
            ],
            "escalation_required": escalation_required,
            "escalation_reasons": escalation_reasons,
        }
        llm_out = _invoke_llm(EXPLANATION_WRITER_SYSTEM_PROMPT, json.dumps(payload_for_llm), cfg)

    opt_exps = (llm_out or {}).get("option_explanations", {})
    for o in all_options:
        o.explanation = opt_exps.get(o.quote_id) or _deterministic_option_explanation(o)

    esc_summary = ""
    if escalation_required:
        esc_summary = (llm_out or {}).get("escalation_summary") or (
            "Human operator review required: " + "; ".join(escalation_reasons)
        )

    ticket = EscalationTicket(
        escalation_required=escalation_required,
        reasons=escalation_reasons,
        summary=esc_summary,
        clarification_questions=clarification_questions,
    )
    return shortlists, ticket
