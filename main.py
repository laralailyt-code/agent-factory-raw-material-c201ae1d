"""原物料風險警示平台 - Main Application

Real-time monitoring of geopolitical events, commodity prices,
and natural disasters that may impact raw material supply chains.
"""

import os
import logging
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from fetcher import (
    fetch_oil_prices,
    fetch_metal_prices,
    fetch_agriculture_prices,
    fetch_news_events,
    fetch_disaster_events,
)
from classifier import classify_events
from risk_scorer import score_risks, RiskAlert
from notifier import send_slack_alert, send_telegram_alert
from materials import MATERIAL_REGISTRY, MaterialCategory

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("raw_material_risk")

# ---------------------------------------------------------------------------
# In-memory state (replaced by DB in production)
# ---------------------------------------------------------------------------
state: dict[str, Any] = {
    "last_price_fetch": None,
    "last_news_fetch": None,
    "latest_prices": {},
    "previous_prices": {},
    "latest_events": [],
    "active_alerts": [],
    "alert_history": [],
    "risk_heatmap": {},
    "startup_time": None,
}

# ---------------------------------------------------------------------------
# Scheduled jobs
# ---------------------------------------------------------------------------

async def price_monitoring_job() -> None:
    """Runs every 5 minutes – fetches commodity prices & scores risks."""
    logger.info("⏰ Running price monitoring job")
    try:
        state["previous_prices"] = dict(state["latest_prices"])

        oil = await fetch_oil_prices()
        metals = await fetch_metal_prices()
        agri = await fetch_agriculture_prices()

        combined: dict[str, float] = {}
        combined.update(oil)
        combined.update(metals)
        combined.update(agri)
        state["latest_prices"] = combined
        state["last_price_fetch"] = datetime.now(timezone.utc).isoformat()

        alerts = score_risks(
            current_prices=combined,
            previous_prices=state["previous_prices"],
            events=state["latest_events"],
            material_registry=MATERIAL_REGISTRY,
        )

        await _process_alerts(alerts)
        _update_heatmap(combined)
        logger.info(f"Price job complete – {len(combined)} prices, {len(alerts)} alerts")
    except Exception:
        logger.exception("Price monitoring job failed")


async def news_scanning_job() -> None:
    """Runs every 15 minutes – scans news & disaster feeds."""
    logger.info("⏰ Running news scanning job")
    try:
        raw_news = await fetch_news_events()
        disasters = await fetch_disaster_events()
        all_raw = raw_news + disasters

        classified = await classify_events(all_raw)
        state["latest_events"] = classified
        state["last_news_fetch"] = datetime.now(timezone.utc).isoformat()

        critical = [e for e in classified if e.get("severity", "") == "critical"]
        if critical:
            alerts = score_risks(
                current_prices=state["latest_prices"],
                previous_prices=state["previous_prices"],
                events=critical,
                material_registry=MATERIAL_REGISTRY,
            )
            await _process_alerts(alerts)

        logger.info(f"News job complete – {len(classified)} events, {len(critical)} critical")
    except Exception:
        logger.exception("News scanning job failed")


async def _process_alerts(alerts: list[RiskAlert]) -> None:
    """Dedup, store, and push alerts."""
    existing_ids = {a.alert_id for a in state["active_alerts"]}
    new_alerts = [a for a in alerts if a.alert_id not in existing_ids]
    if not new_alerts:
        return

    state["active_alerts"].extend(new_alerts)
    state["alert_history"].extend(new_alerts)
    # Keep history bounded
    if len(state["alert_history"]) > 500:
        state["alert_history"] = state["alert_history"][-500:]
    # Keep active alerts bounded (last 50)
    if len(state["active_alerts"]) > 50:
        state["active_alerts"] = state["active_alerts"][-50:]

    for alert in new_alerts:
        await send_slack_alert(alert)
        await send_telegram_alert(alert)


def _update_heatmap(prices: dict[str, float]) -> None:
    """Build a simple risk heatmap keyed by category."""
    heatmap: dict[str, dict[str, Any]] = {}
    for cat in MaterialCategory:
        items = MATERIAL_REGISTRY.get(cat, [])
        affected: list[dict[str, Any]] = []
        for item in items:
            cur = prices.get(item.symbol)
            prev = state["previous_prices"].get(item.symbol)
            if cur is not None and prev is not None and prev != 0:
                pct = ((cur - prev) / prev) * 100
                affected.append({"symbol": item.symbol, "name": item.name_tc, "change_pct": round(pct, 2)})
        heatmap[cat.value] = {
            "items": affected,
            "max_abs_change": max((abs(a["change_pct"]) for a in affected), default=0.0),
        }
    state["risk_heatmap"] = heatmap


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------
scheduler = AsyncIOScheduler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    state["startup_time"] = datetime.now(timezone.utc).isoformat()
    logger.info("🚀 Starting 原物料風險警示平台")

    scheduler.add_job(
        price_monitoring_job,
        trigger=IntervalTrigger(minutes=5),
        id="price_monitor",
        next_run_time=datetime.now(timezone.utc),
    )
    scheduler.add_job(
        news_scanning_job,
        trigger=IntervalTrigger(minutes=15),
        id="news_scanner",
        next_run_time=datetime.now(timezone.utc),
    )
    scheduler.start()
    logger.info("Scheduler started with price (5m) & news (15m) jobs")

    yield

    scheduler.shutdown(wait=False)
    logger.info("Scheduler shut down")


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------
app = FastAPI(
    title="原物料風險警示平台",
    description="Real-time raw material risk monitoring & alerting",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/api/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "startup_time": state["startup_time"],
        "last_price_fetch": state["last_price_fetch"],
        "last_news_fetch": state["last_news_fetch"],
        "active_alerts_count": len(state["active_alerts"]),
        "tracked_materials": sum(len(v) for v in MATERIAL_REGISTRY.values()),
    }


@app.get("/api/dashboard")
async def dashboard() -> dict[str, Any]:
    """Web dashboard payload – risk heatmap, prices, alerts, event timeline."""
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "risk_heatmap": state["risk_heatmap"],
        "latest_prices": state["latest_prices"],
        "active_alerts": [
            a.to_dict() for a in state["active_alerts"]
        ],
        "recent_events": state["latest_events"][:30],
        "alert_history": [
            a.to_dict() for a in state["alert_history"][-50:]
        ],
    }


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, log_level="info")
