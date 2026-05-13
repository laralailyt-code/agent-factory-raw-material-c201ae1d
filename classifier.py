"""classifier.py – AI-powered event classification using Anthropic Claude.

Takes raw events and classifies them by:
- affected material categories
- severity (low / medium / high / critical)
- event type (war, sanctions, natural_disaster, supply_disruption, demand_shift, policy)
"""

import os
import json
import logging
from typing import Any

logger = logging.getLogger("raw_material_risk.classifier")

ANTHROPIC_API_KEY: str = os.environ.get("ANTHROPIC_API_KEY", "")

CLASSIFICATION_PROMPT = """You are a commodity risk analyst. Classify the following event.

Event title: {title}
Event description: {description}
Source: {source_name}

Respond in JSON with exactly these fields:
- "affected_categories": list of categories from ["energy", "metals", "agriculture", "rare_earth"]
- "affected_symbols": list of commodity symbols that may be impacted (e.g. "BRENT", "CU", "WHEAT")
- "severity": one of "low", "medium", "high", "critical"
- "event_type": one of "war", "sanctions", "natural_disaster", "supply_disruption", "demand_shift", "policy", "other"
- "impact_summary": one sentence summary of the potential supply chain impact
- "suggested_action": one sentence recommended action for procurement teams

Respond ONLY with valid JSON, no other text."""


async def classify_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Classify a batch of raw events. Returns events with classification fields merged."""
    classified: list[dict[str, Any]] = []
    for event in events:
        result = await _classify_single(event)
        merged = {**event, **result}
        classified.append(merged)
    return classified


async def _classify_single(event: dict[str, Any]) -> dict[str, Any]:
    """Classify a single event using Claude or rule-based fallback."""
    if ANTHROPIC_API_KEY:
        try:
            return await _classify_with_claude(event)
        except Exception:
            logger.warning("Claude classification failed, falling back to rules")

    return _classify_rule_based(event)


async def _classify_with_claude(event: dict[str, Any]) -> dict[str, Any]:
    """Use Anthropic Claude for classification."""
    import anthropic

    client = anthropic.AsyncAnthropic(api_key=ANTHROPIC_API_KEY)

    prompt = CLASSIFICATION_PROMPT.format(
        title=event.get("title", ""),
        description=event.get("description", ""),
        source_name=event.get("source_name", ""),
    )

    message = await client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=500,
        messages=[{"role": "user", "content": prompt}],
    )

    text = message.content[0].text.strip()
    # Extract JSON from response
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    parsed: dict[str, Any] = json.loads(text)

    # Validate required fields
    required = ["affected_categories", "severity", "event_type"]
    for field in required:
        if field not in parsed:
            raise ValueError(f"Missing field: {field}")

    return parsed


def _classify_rule_based(event: dict[str, Any]) -> dict[str, Any]:
    """Simple keyword-based classification fallback."""
    title = (event.get("title", "") + " " + event.get("description", "")).lower()

    categories: list[str] = []
    symbols: list[str] = []
    event_type = "other"
    severity = "low"

    # Energy keywords
    energy_kw = ["oil", "crude", "opec", "brent", "wti", "natural gas", "lng", "petroleum"]
    if any(kw in title for kw in energy_kw):
        categories.append("energy")
        symbols.extend(["BRENT", "WTI"])

    # Metal keywords
    metal_kw = ["copper", "aluminium", "aluminum", "nickel", "zinc", "steel", "iron ore", "metal"]
    if any(kw in title for kw in metal_kw):
        categories.append("metals")
        symbols.extend(["CU", "ALU", "NI", "ZNC"])

    # Agriculture keywords
    agri_kw = ["wheat", "soybean", "soy", "corn", "maize", "grain", "crop", "harvest", "drought", "fertilizer"]
    if any(kw in title for kw in agri_kw):
        categories.append("agriculture")
        symbols.extend(["SOYBEAN", "WHEAT", "CORN"])

    # Rare earth
    rare_kw = ["rare earth", "lithium", "cobalt", "critical mineral"]
    if any(kw in title for kw in rare_kw):
        categories.append("rare_earth")

    # Default if nothing matched
    if not categories:
        categories.append("energy")

    # Event type
    if any(kw in title for kw in ["war", "conflict", "military", "attack", "invasion"]):
        event_type = "war"
        severity = "critical"
    elif any(kw in title for kw in ["sanction", "tariff", "trade war", "embargo", "ban", "export control"]):
        event_type = "sanctions"
        severity = "high"
    elif any(kw in title for kw in ["earthquake", "hurricane", "typhoon", "flood", "drought", "wildfire", "tsunami"]):
        event_type = "natural_disaster"
        severity = "high"
    elif any(kw in title for kw in ["disruption", "shutdown", "outage", "strike", "blockade"]):
        event_type = "supply_disruption"
        severity = "high"
    elif any(kw in title for kw in ["cut", "reduce", "opec", "quota"]):
        event_type = "policy"
        severity = "medium"
    elif any(kw in title for kw in ["demand", "growth", "slowdown", "recession"]):
        event_type = "demand_shift"
        severity = "medium"

    return {
        "affected_categories": categories,
        "affected_symbols": list(set(symbols)),
        "severity": severity,
        "event_type": event_type,
        "impact_summary": f"Rule-based: potential impact on {', '.join(categories)}.",
        "suggested_action": "Review current inventory levels and consider hedging strategies.",
    }
