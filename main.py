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
from fastapi.responses import HTMLResponse, JSONResponse
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from fetcher import (
    fetch_oil_prices,
    fetch_metal_prices,
    fetch_agriculture_prices,
    fetch_news_events,
    fetch_disaster_events,
    fetch_baseline_prices_sync,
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
        # 只有當 latest_prices 已經有資料時才更新 previous
        # (防止首次跑時把 lifespan seed 的 baseline 覆蓋成空 dict)
        if state["latest_prices"]:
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

    # 啟動時 seed previous_prices · 用 yfinance 抓「~1 週前」的真實價格
    # 這樣首次 price_monitoring_job 跑完就有真實漲跌% · 不會顯示 0.00%
    try:
        baseline = fetch_baseline_prices_sync()
        if baseline:
            state["previous_prices"] = baseline
            logger.info(f"Seeded previous_prices with {len(baseline)} symbols")
    except Exception:
        logger.exception("Baseline seed failed · 將從 0 開始累積")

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


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>原物料風險警示平台</title>
<script src="https://cdn.tailwindcss.com"></script>
<style>
  body { font-family: ui-sans-serif, system-ui, "Noto Sans TC", sans-serif; }
  @keyframes pulse-dot { 0%,100% { opacity:1; transform:scale(1);} 50% { opacity:0.5; transform:scale(1.4);} }
  .live-dot { animation: pulse-dot 2s ease-in-out infinite; }
</style>
</head>
<body class="min-h-screen bg-gradient-to-br from-slate-50 via-white to-violet-50/40">
<main class="max-w-6xl mx-auto px-6 py-12 lg:py-16">
  <header class="mb-10">
    <div class="flex items-center gap-2 mb-3">
      <span class="inline-block w-2 h-2 rounded-full bg-emerald-500 live-dot"></span>
      <span class="text-[11px] font-bold tracking-[0.15em] uppercase text-emerald-600" id="last-updated">Live</span>
    </div>
    <h1 class="text-4xl lg:text-5xl font-bold text-slate-900 tracking-tight mb-2">原物料風險警示平台</h1>
    <p class="text-slate-600">Real-time raw material risk monitoring &amp; alerting · Powered by Claude Sonnet 4.5</p>
  </header>

  <section class="relative overflow-hidden rounded-2xl bg-gradient-to-br from-violet-600 via-purple-600 to-indigo-600 text-white shadow-xl shadow-violet-500/20 mb-12">
    <div class="absolute -top-24 -right-24 w-72 h-72 bg-white/10 rounded-full blur-3xl pointer-events-none"></div>
    <div class="relative p-8 lg:p-10">
      <div class="flex items-center gap-2 mb-5">
        <span class="text-2xl">✨</span>
        <span class="text-[11px] font-bold tracking-[0.15em] uppercase text-white/85">即時風險摘要</span>
      </div>
      <h2 class="text-2xl lg:text-3xl font-bold leading-snug mb-4" id="active-alerts-count">載入中...</h2>
      <p class="text-base text-white/90" id="alert-summary">系統每 5 分鐘抓商品價 · 每 15 分鐘掃新聞 · 即時計算風險分數推 Slack / Telegram</p>
    </div>
  </section>

  <div class="grid grid-cols-1 md:grid-cols-2 gap-6 mb-10">
    <div class="bg-white rounded-2xl p-6 ring-1 ring-slate-200 shadow-sm">
      <h3 class="text-sm font-bold text-slate-500 uppercase tracking-widest mb-4">最新商品價</h3>
      <div id="prices" class="space-y-2 text-sm">載入中...</div>
    </div>
    <div class="bg-white rounded-2xl p-6 ring-1 ring-slate-200 shadow-sm">
      <h3 class="text-sm font-bold text-slate-500 uppercase tracking-widest mb-4">風險分類熱圖</h3>
      <div id="heatmap" class="space-y-2 text-sm">載入中...</div>
    </div>
  </div>

  <section class="mb-10">
    <h2 class="text-xl font-bold text-slate-900 mb-4">📰 近期事件</h2>
    <div id="events" class="space-y-4">載入中...</div>
  </section>

  <footer class="mt-16 pt-6 border-t border-slate-200 text-center text-xs text-slate-400">
    Agent Factory 自動產出 · 一句話 → 5 個 agent 接力 → 上線的 AI 產品
    <br>Powered by Claude Opus 4.6 · 部署於 Render
    <br><a href="/docs" class="text-violet-600 hover:underline">API 互動文件 (Swagger)</a> · <a href="/api/dashboard" class="text-violet-600 hover:underline">原始 JSON</a>
  </footer>
</main>

<script>
const SEVERITY = {
  critical: { color: "bg-rose-100 text-rose-700 ring-rose-200", icon: "🔴" },
  high:     { color: "bg-rose-50 text-rose-700 ring-rose-200", icon: "🔴" },
  medium:   { color: "bg-amber-50 text-amber-700 ring-amber-200", icon: "🟡" },
  low:      { color: "bg-emerald-50 text-emerald-700 ring-emerald-200", icon: "🟢" },
};
const CAT_NAME = { energy: "能源", metals: "金屬", agriculture: "農產", rare_earth: "稀土" };

async function loadDashboard() {
  try {
    const r = await fetch("/api/dashboard");
    const d = await r.json();
    document.getElementById("last-updated").textContent = "Live · " + new Date(d.generated_at).toLocaleString("zh-TW");

    const alertsN = (d.active_alerts || []).length;
    document.getElementById("active-alerts-count").textContent = alertsN > 0
      ? `🚨 ${alertsN} 個 active alert 待處理`
      : "✅ 目前無 active alert · 系統監控中";

    // Prices
    const prices = d.latest_prices || {};
    const pe = document.getElementById("prices");
    pe.innerHTML = Object.entries(prices).map(([sym, v]) =>
      `<div class="flex justify-between"><span class="font-mono text-slate-700">${sym}</span><span class="font-bold">${v.toLocaleString()}</span></div>`
    ).join("") || "<div class='text-slate-400'>(尚未抓到價格)</div>";

    // Heatmap
    const hm = d.risk_heatmap || {};
    const he = document.getElementById("heatmap");
    he.innerHTML = Object.entries(hm).map(([cat, info]) => {
      const max = info.max_abs_change || 0;
      const tone = max > 5 ? SEVERITY.high : max > 2 ? SEVERITY.medium : SEVERITY.low;
      return `<div class="flex justify-between items-center p-2 rounded-lg ring-1 ${tone.color}">
        <span>${tone.icon} ${CAT_NAME[cat] || cat}</span>
        <span class="font-bold">${max.toFixed(2)}%</span>
      </div>`;
    }).join("");

    // Events
    const ev = document.getElementById("events");
    const events = d.recent_events || [];
    if (events.length === 0) {
      ev.innerHTML = "<div class='text-slate-400'>(尚未抓到新聞事件)</div>";
    } else {
      ev.innerHTML = events.slice(0, 10).map(e => {
        const sev = SEVERITY[e.severity] || SEVERITY.medium;
        return `<article class="bg-white rounded-2xl p-5 ring-1 ring-slate-200 shadow-sm">
          <div class="flex items-start justify-between gap-3 mb-2">
            <h3 class="font-bold text-slate-900">${e.title || "(no title)"}</h3>
            <span class="text-xs font-bold px-2 py-1 rounded-full ring-1 ${sev.color} whitespace-nowrap">
              ${sev.icon} ${e.severity || "?"}
            </span>
          </div>
          <p class="text-sm text-slate-600 mb-2">${e.description || ""}</p>
          <div class="flex gap-2 flex-wrap text-xs text-slate-500">
            <span>📅 ${e.published_at ? new Date(e.published_at).toLocaleString("zh-TW") : "?"}</span>
            <span>📰 ${e.source_name || "?"}</span>
            ${(e.affected_categories || []).map(c => `<span class="px-2 py-0.5 bg-violet-50 text-violet-700 rounded-full">${CAT_NAME[c] || c}</span>`).join("")}
            ${(e.affected_symbols || []).map(s => `<span class="px-2 py-0.5 bg-slate-100 text-slate-700 rounded-full font-mono">${s}</span>`).join("")}
          </div>
          ${e.suggested_action ? `<div class="mt-3 p-3 rounded-xl bg-amber-50 ring-1 ring-amber-200 text-xs">💡 <strong>${e.suggested_action}</strong></div>` : ""}
        </article>`;
      }).join("");
    }
  } catch (err) {
    document.getElementById("active-alerts-count").textContent = "❌ 載入失敗: " + err.message;
  }
}
loadDashboard();
setInterval(loadDashboard, 30000);
</script>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
async def root() -> HTMLResponse:
    """HTML dashboard · 給人看的 · /api/dashboard 是給機器看的 JSON。"""
    return HTMLResponse(DASHBOARD_HTML)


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
