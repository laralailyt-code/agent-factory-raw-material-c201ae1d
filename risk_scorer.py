"""risk_scorer.py – Risk scoring engine.

Combines price movements with classified events to generate risk alerts
with level, affected materials, price change %, and suggested actions.
"""

import hashlib
import logging
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from materials import MaterialItem, MaterialCategory

logger = logging.getLogger("raw_material_risk.risk_scorer")


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


# Thresholds for price change % (absolute value)
PRICE_THRESHOLDS: dict[RiskLevel, float] = {
    RiskLevel.LOW: 1.0,
    RiskLevel.MEDIUM: 3.0,
    RiskLevel.HIGH: 5.0,
    RiskLevel.CRITICAL: 8.0,
}


@dataclass
class RiskAlert:
    alert_id: str
    timestamp: str
    risk_level: str
    title: str
    affected_items: list[str]
    price_changes: dict[str, float]
    trigger_event: str
    impact_summary: str
    suggested_action: str
    raw_events: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def format_card(self) -> str:
        """Format as a human-readable alert card."""
        level_emoji = {
            "critical": "🔴",
            "high": "🟠",
            "medium": "🟡",
            "low": "🟢",
        }
        emoji = level_emoji.get(self.risk_level, "⚪")

        changes_str = ""
        for sym, pct in self.price_changes.items():
            arrow = "📈" if pct > 0 else "📉"
            changes_str += f"  {arrow} {sym}: {pct:+.2f}%\n"

        items_str = ", ".join(self.affected_items) if self.affected_items else "N/A"

        card = (
            f"{emoji} *風險等級: {self.risk_level.upper()}*\n"
            f"📋 {self.title}\n"
            f"──────────────\n"
            f"⏰ {self.timestamp}\n"
            f"📦 影響品項: {items_str}\n"
            f"💰 價格變動:\n{changes_str}"
            f"📝 影響分析: {self.impact_summary}\n"
            f"✅ 建議行動: {self.suggested_action}\n"
            f"──────────────\n"
            f"🔖 Alert ID: {self.alert_id[:8]}"
        )
        return card


def _generate_alert_id(title: str, symbols: list[str], timestamp: str) -> str:
    raw = f"{title}|{'|'.join(sorted(symbols))}|{timestamp[:16]}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _risk_level_from_pct(abs_pct: float) -> RiskLevel:
    if abs_pct >= PRICE_THRESHOLDS[RiskLevel.CRITICAL]:
        return RiskLevel.CRITICAL
    if abs_pct >= PRICE_THRESHOLDS[RiskLevel.HIGH]:
        return RiskLevel.HIGH
    if abs_pct >= PRICE_THRESHOLDS[RiskLevel.MEDIUM]:
        return RiskLevel.MEDIUM
    return RiskLevel.LOW


def _severity_to_risk(severity: str) -> RiskLevel:
    mapping = {
        "critical": RiskLevel.CRITICAL,
        "high": RiskLevel.HIGH,
        "medium": RiskLevel.MEDIUM,
        "low": RiskLevel.LOW,
    }
    return mapping.get(severity, RiskLevel.LOW)


def score_risks(
    current_prices: dict[str, float],
    previous_prices: dict[str, float],
    events: list[dict[str, Any]],
    material_registry: dict[MaterialCategory, list[MaterialItem]],
) -> list[RiskAlert]:
    """Score risks from price changes and events, return list of alerts."""
    alerts: list[RiskAlert] = []
    now_iso = datetime.now(timezone.utc).isoformat()

    # --- 1) Price-based alerts ---
    price_changes: dict[str, float] = {}
    for symbol, current in current_prices.items():
        prev = previous_prices.get(symbol)
        if prev is not None and prev != 0:
            pct = ((current - prev) / prev) * 100
            if abs(pct) >= PRICE_THRESHOLDS[RiskLevel.LOW]:
                price_changes[symbol] = round(pct, 2)

    if price_changes:
        max_abs = max(abs(v) for v in price_changes.values())
        level = _risk_level_from_pct(max_abs)

        # Only generate alert if at least MEDIUM
        if level in (RiskLevel.MEDIUM, RiskLevel.HIGH, RiskLevel.CRITICAL):
            affected_symbols = list(price_changes.keys())
            affected_names = _symbols_to_names(affected_symbols, material_registry)

            alert = RiskAlert(
                alert_id=_generate_alert_id("price_movement", affected_symbols, now_iso),
                timestamp=now_iso,
                risk_level=level.value,
                title="原物料價格劇烈波動警示",
                affected_items=affected_names,
                price_changes=price_changes,
                trigger_event="price_movement",
                impact_summary=f"偵測到 {len(price_changes)} 項原物料價格顯著變動，最大波動 {max_abs:.1f}%。",
                suggested_action=_action_for_level(level, "price"),
            )
            alerts.append(alert)

    # --- 2) Event-based alerts ---
    for event in events:
        severity = event.get("severity", "low")
        level = _severity_to_risk(severity)

        # Only alert on MEDIUM+
        if level in (RiskLevel.LOW,):
            continue

        affected_symbols = event.get("affected_symbols", [])
        affected_names = _symbols_to_names(affected_symbols, material_registry)

        # Compute price changes for affected symbols
        evt_price_changes: dict[str, float] = {}
        for sym in affected_symbols:
            cur = current_prices.get(sym)
            prev = previous_prices.get(sym)
            if cur is not None and prev is not None and prev != 0:
                pct = ((cur - prev) / prev) * 100
                evt_price_changes[sym] = round(pct, 2)

        # Elevate risk if both event severity and price movement are high
        if evt_price_changes:
            max_price = max(abs(v) for v in evt_price_changes.values())
            price_level = _risk_level_from_pct(max_price)
            if _level_rank(price_level) > _level_rank(level):
                level = price_level

        alert = RiskAlert(
            alert_id=_generate_alert_id(
                event.get("title", ""), affected_symbols, now_iso
            ),
            timestamp=now_iso,
            risk_level=level.value,
            title=event.get("title", "Unknown Event"),
            affected_items=affected_names,
            price_changes=evt_price_changes,
            trigger_event=event.get("event_type", "other"),
            impact_summary=event.get("impact_summary", ""),
            suggested_action=event.get("suggested_action", _action_for_level(level, "event")),
            raw_events=[event],
        )
        alerts.append(alert)

    # Sort by severity descending
    rank_map = {"critical": 4, "high": 3, "medium": 2, "low": 1}
    alerts.sort(key=lambda a: rank_map.get(a.risk_level, 0), reverse=True)

    logger.info(f"Scored {len(alerts)} risk alerts")
    return alerts


def _level_rank(level: RiskLevel) -> int:
    return {RiskLevel.LOW: 1, RiskLevel.MEDIUM: 2, RiskLevel.HIGH: 3, RiskLevel.CRITICAL: 4}[level]


def _symbols_to_names(
    symbols: list[str],
    registry: dict[MaterialCategory, list[MaterialItem]],
) -> list[str]:
    lookup: dict[str, str] = {}
    for items in registry.values():
        for item in items:
            lookup[item.symbol] = item.name_tc
    return [lookup.get(s, s) for s in symbols]


def _action_for_level(level: RiskLevel, trigger: str) -> str:
    actions = {
        RiskLevel.CRITICAL: "立即召開採購緊急會議，評估是否提前鎖定庫存或啟動替代供應商。",
        RiskLevel.HIGH: "通知採購團隊密切關注，考慮增加安全庫存並評估避險工具。",
        RiskLevel.MEDIUM: "持續監控市場動態，評估現有合約條款與庫存水位。",
        RiskLevel.LOW: "列入觀察清單，定期追蹤。",
    }
    return actions.get(level, "持續監控。")
