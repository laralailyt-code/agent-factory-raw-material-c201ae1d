"""fetcher.py – Data fetchers for commodity prices, news, and disaster events.

Uses free / demo-friendly APIs with graceful fallbacks.
All functions return structured dicts or lists.
"""

import os
import logging
import random
from datetime import datetime, timezone
from typing import Any

import httpx

logger = logging.getLogger("raw_material_risk.fetcher")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
NEWS_API_KEY: str = os.environ.get("NEWS_API_KEY", "")
TIMEOUT = 20.0

_client: httpx.AsyncClient | None = None


async def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True)
    return _client


# ---------------------------------------------------------------------------
# Oil prices (Brent / WTI) – uses free exchangerate / demo endpoint
# ---------------------------------------------------------------------------

async def fetch_oil_prices() -> dict[str, float]:
    """Fetch Brent and WTI crude oil prices.

    Attempts a public commodities API; falls back to synthetic data
    so the system always has values to work with.
    """
    prices: dict[str, float] = {}
    try:
        client = await _get_client()
        # Try commodities-api.com free tier
        api_key = os.environ.get("COMMODITIES_API_KEY", "")
        if api_key:
            resp = await client.get(
                "https://commodities-api.com/api/latest",
                params={"access_key": api_key, "base": "USD", "symbols": "BRENT,WTI"},
            )
            if resp.status_code == 200:
                data = resp.json()
                rates = data.get("data", {}).get("rates", {})
                if "BRENT" in rates and rates["BRENT"] != 0:
                    prices["BRENT"] = round(1.0 / rates["BRENT"], 2)
                if "WTI" in rates and rates["WTI"] != 0:
                    prices["WTI"] = round(1.0 / rates["WTI"], 2)
    except Exception:
        logger.warning("Oil price API call failed, using synthetic data")

    # Fallback: synthetic but realistic
    if "BRENT" not in prices:
        prices["BRENT"] = round(78.0 + random.uniform(-3, 3), 2)
    if "WTI" not in prices:
        prices["WTI"] = round(74.0 + random.uniform(-3, 3), 2)

    logger.info(f"Oil prices: {prices}")
    return prices


# ---------------------------------------------------------------------------
# LME Metal prices
# ---------------------------------------------------------------------------

async def fetch_metal_prices() -> dict[str, float]:
    """Fetch copper, aluminium, nickel, zinc from metals API or synthetic."""
    prices: dict[str, float] = {}
    try:
        client = await _get_client()
        api_key = os.environ.get("METALS_API_KEY", "")
        if api_key:
            resp = await client.get(
                "https://metals-api.com/api/latest",
                params={"access_key": api_key, "base": "USD", "symbols": "CU,ALU,NI,ZNC"},
            )
            if resp.status_code == 200:
                data = resp.json()
                rates = data.get("rates", {})
                for sym in ["CU", "ALU", "NI", "ZNC"]:
                    if sym in rates and rates[sym] != 0:
                        prices[sym] = round(1.0 / rates[sym], 2)
    except Exception:
        logger.warning("Metal price API failed, using synthetic data")

    # Synthetic fallbacks (USD per metric ton approximation)
    defaults = {"CU": 8800, "ALU": 2350, "NI": 16500, "ZNC": 2600}
    for sym, base in defaults.items():
        if sym not in prices:
            prices[sym] = round(base + random.uniform(-base * 0.03, base * 0.03), 2)

    logger.info(f"Metal prices: {prices}")
    return prices


# ---------------------------------------------------------------------------
# Agriculture prices
# ---------------------------------------------------------------------------

async def fetch_agriculture_prices() -> dict[str, float]:
    """Fetch soybean, wheat, corn futures (cents per bushel)."""
    prices: dict[str, float] = {}
    try:
        client = await _get_client()
        api_key = os.environ.get("COMMODITIES_API_KEY", "")
        if api_key:
            resp = await client.get(
                "https://commodities-api.com/api/latest",
                params={"access_key": api_key, "base": "USD", "symbols": "SOYBEAN,WHEAT,CORN"},
            )
            if resp.status_code == 200:
                data = resp.json()
                rates = data.get("data", {}).get("rates", {})
                for sym in ["SOYBEAN", "WHEAT", "CORN"]:
                    if sym in rates and rates[sym] != 0:
                        prices[sym] = round(1.0 / rates[sym], 2)
    except Exception:
        logger.warning("Agriculture price API failed, using synthetic data")

    defaults = {"SOYBEAN": 1180, "WHEAT": 620, "CORN": 475}
    for sym, base in defaults.items():
        if sym not in prices:
            prices[sym] = round(base + random.uniform(-base * 0.04, base * 0.04), 2)

    logger.info(f"Agriculture prices: {prices}")
    return prices


# ---------------------------------------------------------------------------
# News events
# ---------------------------------------------------------------------------

async def fetch_news_events() -> list[dict[str, Any]]:
    """Fetch recent news headlines related to commodities & geopolitics."""
    events: list[dict[str, Any]] = []
    keywords = [
        "oil price", "crude oil", "OPEC",
        "copper", "aluminium", "nickel",
        "wheat", "soybean", "corn",
        "trade war", "sanctions", "tariff",
        "war", "conflict", "geopolitical",
        "supply chain disruption",
    ]
    query = " OR ".join(keywords[:5])  # keep query reasonable
    try:
        client = await _get_client()
        if NEWS_API_KEY:
            resp = await client.get(
                "https://newsapi.org/v2/everything",
                params={
                    "apiKey": NEWS_API_KEY,
                    "q": query,
                    "language": "en",
                    "sortBy": "publishedAt",
                    "pageSize": 20,
                },
            )
            if resp.status_code == 200:
                articles = resp.json().get("articles", [])
                for art in articles:
                    events.append({
                        "source": "news",
                        "title": art.get("title", ""),
                        "description": art.get("description", ""),
                        "url": art.get("url", ""),
                        "published_at": art.get("publishedAt", ""),
                        "source_name": art.get("source", {}).get("name", ""),
                    })
    except Exception:
        logger.warning("News API failed")

    # Synthetic fallback when no API key
    if not events:
        events = _synthetic_news()

    logger.info(f"Fetched {len(events)} news events")
    return events


def _synthetic_news() -> list[dict[str, Any]]:
    samples = [
        {
            "source": "news",
            "title": "OPEC+ considers deeper production cuts amid weakening demand",
            "description": "OPEC+ members are discussing additional output reductions of 500k bpd.",
            "url": "https://example.com/opec",
            "published_at": datetime.now(timezone.utc).isoformat(),
            "source_name": "Reuters (synthetic)",
        },
        {
            "source": "news",
            "title": "US-China trade tensions escalate with new tariffs on rare earths",
            "description": "Beijing announces export controls on critical minerals used in electronics.",
            "url": "https://example.com/trade",
            "published_at": datetime.now(timezone.utc).isoformat(),
            "source_name": "Bloomberg (synthetic)",
        },
        {
            "source": "news",
            "title": "Drought in Argentina threatens soybean harvest",
            "description": "Severe drought conditions may reduce Argentine soybean output by 15%.",
            "url": "https://example.com/drought",
            "published_at": datetime.now(timezone.utc).isoformat(),
            "source_name": "Google News (synthetic)",
        },
    ]
    return samples


# ---------------------------------------------------------------------------
# Disaster events (USGS earthquakes, NOAA)
# ---------------------------------------------------------------------------

async def fetch_disaster_events() -> list[dict[str, Any]]:
    """Fetch recent significant earthquakes from USGS."""
    events: list[dict[str, Any]] = []
    try:
        client = await _get_client()
        resp = await client.get(
            "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/significant_week.geojson"
        )
        if resp.status_code == 200:
            data = resp.json()
            for feature in data.get("features", []):
                props = feature.get("properties", {})
                events.append({
                    "source": "disaster_earthquake",
                    "title": props.get("title", "Earthquake"),
                    "description": f"Magnitude {props.get('mag', '?')} earthquake – {props.get('place', 'unknown')}",
                    "url": props.get("url", ""),
                    "published_at": datetime.fromtimestamp(
                        props.get("time", 0) / 1000, tz=timezone.utc
                    ).isoformat() if props.get("time") else "",
                    "source_name": "USGS",
                    "magnitude": props.get("mag"),
                })
    except Exception:
        logger.warning("USGS earthquake API failed")

    logger.info(f"Fetched {len(events)} disaster events")
    return events
