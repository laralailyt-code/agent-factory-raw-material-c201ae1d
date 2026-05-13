"""notifier.py – Alert notification via Slack webhook and Telegram.

Sends formatted risk alert cards to configured channels.
"""

import os
import logging
from typing import Any

import httpx

logger = logging.getLogger("raw_material_risk.notifier")

SLACK_WEBHOOK_URL: str = os.environ.get("SLACK_WEBHOOK_URL", "")
TELEGRAM_BOT_TOKEN: str = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID: str = os.environ.get("TELEGRAM_CHAT_ID", "")

TIMEOUT = 15.0


def _build_slack_payload(alert: Any) -> dict[str, Any]:
    """Build a Slack Block Kit message from a RiskAlert."""
    level_emoji = {
        "critical": ":red_circle:",
        "high": ":large_orange_circle:",
        "medium": ":large_yellow_circle:",
        "low": ":large_green_circle:",
    }
    emoji = level_emoji.get(alert.risk_level, ":white_circle:")

    changes_lines: list[str] = []
    for sym, pct in alert.price_changes.items():
        arrow = ":chart_with_upwards_trend:" if pct > 0 else ":chart_with_downwards_trend:"
        changes_lines.append(f"{arrow} *{sym}*: {pct:+.2f}%")
    changes_text = "\n".join(changes_lines) if changes_lines else "_暫無價格數據_"

    items_str = ", ".join(alert.affected_items) if alert.affected_items else "N/A"

    blocks: list[dict[str, Any]] = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"{emoji.replace(':', '')} 原物料風險警示",
                "emoji": True,
            },
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*風險等級:*\n{emoji} {alert.risk_level.upper()}"},
                {"type": "mrkdwn", "text": f"*事件類型:*\n{alert.trigger_event}"},
                {"type": "mrkdwn", "text": f"*影響品項:*\n{items_str}"},
                {"type": "mrkdwn", "text": f"*時間:*\n{alert.timestamp[:19]}"},
            ],
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*📋 {alert.title}*"},
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*💰 價格變動:*\n{changes_text}"},
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*📝 影響分析:* {alert.impact_summary}"},
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*✅ 建議行動:* {alert.suggested_action}"},
        },
        {"type": "divider"},
    ]

    return {
        "text": f"原物料風險警示: {alert.risk_level.upper()} - {alert.title}",
        "blocks": blocks,
    }


async def send_slack_alert(alert: Any) -> bool:
    """Send alert to Slack via webhook. Returns True on success."""
    if not SLACK_WEBHOOK_URL:
        logger.debug("Slack webhook not configured, skipping")
        return False

    try:
        payload = _build_slack_payload(alert)
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            resp = await client.post(SLACK_WEBHOOK_URL, json=payload)
            if resp.status_code == 200:
                logger.info(f"Slack alert sent: {alert.alert_id[:8]} [{alert.risk_level}]")
                return True
            else:
                logger.warning(f"Slack webhook returned {resp.status_code}: {resp.text}")
                return False
    except Exception:
        logger.exception("Failed to send Slack alert")
        return False


async def send_telegram_alert(alert: Any) -> bool:
    """Send alert to Telegram chat. Returns True on success."""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logger.debug("Telegram not configured, skipping")
        return False

    try:
        text = alert.format_card()
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = {
            "chat_id": TELEGRAM_CHAT_ID,
            "text": text,
            "parse_mode": "Markdown",
            "disable_web_page_preview": True,
        }

        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code == 200:
                result = resp.json()
                if result.get("ok"):
                    logger.info(f"Telegram alert sent: {alert.alert_id[:8]} [{alert.risk_level}]")
                    return True
                else:
                    logger.warning(f"Telegram API error: {result}")
                    return False
            else:
                logger.warning(f"Telegram returned {resp.status_code}: {resp.text}")
                return False
    except Exception:
        logger.exception("Failed to send Telegram alert")
        return False
