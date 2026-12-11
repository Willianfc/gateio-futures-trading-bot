import asyncio
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from config import Settings
from exchange.contracts import ContractDiscovery
from exchange.gate_rest import GateRestClient
from exchange.gate_ws import GateWebSocketClient
from execution.base import ExecutionBroker
from execution.paper import PaperBroker
from features.btc_regime import BTCRegimeTracker
from features.derivatives import DerivativesStore
from market.market_state import MarketStateManager
from monitoring.health import HealthMonitor
from monitoring.metrics import MetricsCollector
from portfolio.cycle_manager import CycleManager
from portfolio.manager import PortfolioManager
from storage.database import Database
from storage.repository import Repository
from strategy.scorer import LongShortScorer
from strategy.selector import CandidateSelector
from telegram import TelegramNotifier

logger = logging.getLogger(__name__)

# Shared state (singleton for the running bot)
APP_STATE: dict[str, Any] = {
    "settings": None,
    "market": None,
    "selector": None,
    "portfolio": None,
    "cycle": None,
    "health": None,
    "metrics": None,
    "telegram": None,
    "ws_clients": [],
    "status": "STARTING",
    "last_scan": None,
}


def create_app(
    settings: Settings,
    market: MarketStateManager,
    selector: CandidateSelector,
    portfolio: PortfolioManager,
    cycle: CycleManager,
    health: HealthMonitor,
    metrics: MetricsCollector,
    telegram: TelegramNotifier,
    broker: ExecutionBroker,
) -> FastAPI:
    APP_STATE.update({
        "settings": settings,
        "market": market,
        "selector": selector,
        "portfolio": portfolio,
        "cycle": cycle,
        "health": health,
        "metrics": metrics,
        "telegram": telegram,
        "broker": broker,
    })

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # startup broadcast loop
        task = asyncio.create_task(broadcast_loop())
        yield
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    app = FastAPI(title="Gate.io Trading Bot", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    async def health_endpoint():
        health_status = await health.status() if health else None
        return {
            "status": APP_STATE.get("status"),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "kill_switch": health_status.kill_switch if health_status else False,
        }

    @app.get("/status")
    async def status_endpoint():
        market = APP_STATE.get("market")
        portfolio = APP_STATE.get("portfolio")
        metrics = APP_STATE.get("metrics")
        snapshots = await market.snapshot() if market else {}
        metrics_data = await metrics.calculate() if metrics else {}
        positions = portfolio.risk.to_dict() if portfolio else {"positions": []}
        if settings.live_trading:
            positions = (await build_dashboard_message())["portfolio"]
        return {
            "status": APP_STATE.get("status"),
            "last_scan": APP_STATE.get("last_scan"),
            "tracked_symbols": len(snapshots),
            "open_positions": positions,
            "metrics": metrics_data,
        }

    @app.get("/positions")
    async def positions_endpoint():
        portfolio = APP_STATE.get("portfolio")
        if not portfolio:
            return []
        if settings.live_trading:
            return (await build_dashboard_message())["portfolio"]
        return portfolio.risk.to_dict()

    @app.get("/signals")
    async def signals():
        repo: Repository = APP_STATE["portfolio"].repository
        return await repo.fetchall("SELECT * FROM signals ORDER BY timestamp DESC LIMIT 50")

    @app.get("/cycles")
    async def cycles():
        repo: Repository = APP_STATE["portfolio"].repository
        return await repo.get_cycles(limit=50)

    @app.get("/market")
    async def market_snapshot():
        market = APP_STATE.get("market")
        if not market:
            return {}
        snapshots = await market.snapshot()
        selector = APP_STATE.get("selector")
        if selector:
            for sym, snap in snapshots.items():
                ls, ss = selector.score_map.get(sym, (0.0, 0.0))
                snap["long_score"] = ls
                snap["short_score"] = ss
        return snapshots

    @app.get("/config")
    async def config():
        s = APP_STATE.get("settings")
        return {
            "live_trading": s.live_trading if s else False,
            "total_capital_usd": s.total_capital_usd if s else 0,
            "max_positions": s.max_positions if s else 0,
            "margin_per_position_usd": s.margin_per_position_usd if s else 0,
            "default_leverage": s.default_leverage if s else 0,
            "min_entry_score": s.min_entry_score if s else 0,
        }

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket):
        await websocket.accept()
        APP_STATE["ws_clients"].append(websocket)
        try:
            # Send initial state
            await send_full_state(websocket)
            while True:
                msg = await websocket.receive_text()
                data = json.loads(msg)
                if data.get("action") == "ping":
                    await websocket.send_json({"type": "pong", "timestamp": now_iso()})
        except WebSocketDisconnect:
            pass
        finally:
            if websocket in APP_STATE["ws_clients"]:
                APP_STATE["ws_clients"].remove(websocket)

    return app


async def broadcast_loop():
    while True:
        try:
            await asyncio.sleep(1)
            await broadcast_state()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error(f"Broadcast loop error: {exc}")


async def broadcast_state():
    message = await build_dashboard_message()
    disconnected = []
    for ws in APP_STATE["ws_clients"]:
        try:
            await ws.send_json(message)
        except Exception:
            disconnected.append(ws)
    for ws in disconnected:
        try:
            APP_STATE["ws_clients"].remove(ws)
        except ValueError:
            pass


async def send_full_state(websocket: WebSocket):
    message = await build_dashboard_message()
    await websocket.send_json(message)


async def build_dashboard_message() -> dict[str, Any]:
    market = APP_STATE.get("market")
    portfolio = APP_STATE.get("portfolio")
    metrics = APP_STATE.get("metrics")
    health = APP_STATE.get("health")

    snapshots = await market.snapshot() if market else {}
    selector = APP_STATE.get("selector")
    if selector:
        for sym, snap in snapshots.items():
            ls, ss = selector.score_map.get(sym, (0.0, 0.0))
            snap["long_score"] = ls
            snap["short_score"] = ss
    symbols = sorted(snapshots.keys())[:50]
    market_data = {s: snapshots[s] for s in symbols}

    metrics_data = await metrics.calculate() if metrics else {}
    health_status = await health.status() if health else None

    portfolio_state = portfolio.risk.to_dict() if portfolio else {"positions": [], "net_pnl": 0}
    repo: Repository | None = APP_STATE.get("repo")
    settings_obj = APP_STATE.get("settings")
    live = bool(settings_obj.live_trading) if settings_obj else False
    closed_trades = await repo.get_closed_positions(limit=30, live=live) if repo else []
    initial_capital = settings_obj.total_capital_usd if settings_obj else 0.0
    realized_pnl = metrics_data.get("net_pnl", 0.0)
    unrealized_pnl = portfolio_state.get("net_pnl", 0.0)

    equity = {
        "initial": initial_capital,
        "realized": realized_pnl,
        "unrealized": unrealized_pnl,
        "current": initial_capital + realized_pnl + unrealized_pnl,
        "live": live,
    }
    reconciliation_issues: list[str] = []
    if live:
        broker = APP_STATE.get("broker")
        try:
            snapshot = await broker.exchange_snapshot()
            saved = await repo.get_open_positions() if repo else []
            reconciliation_issues = broker.reconciliation_issues(snapshot, saved)
            if not reconciliation_issues and broker.reconciliation_blocked:
                reconciliation_issues = ["Reinicio manual necessario apos reconciliacao"]
            account = snapshot["account"]
            available = float(account["available"])
            real_positions = []
            for pos in snapshot["positions"]:
                symbol = pos["contract"]
                size = int(float(pos["size"]))
                real_positions.append({
                    "symbol": symbol,
                    "direction": "LONG" if size > 0 else "SHORT",
                    "size": abs(size),
                    "entry_price": float(pos.get("entry_price") or 0),
                    "current_price": float(pos.get("mark_price") or 0),
                    "margin": float(pos.get("margin") or 0),
                    "leverage": float(pos.get("leverage") or 0),
                    "unrealized_pnl": float(pos.get("unrealised_pnl") or 0),
                    "managed": symbol != "BTC_USDT" and symbol not in reconciliation_issues,
                })
            managed_positions = [pos for pos in real_positions if pos["managed"]]
            external_positions = [pos for pos in real_positions if not pos["managed"]]
            open_pnl = sum(pos["unrealized_pnl"] for pos in managed_positions)
            external_pnl = sum(pos["unrealized_pnl"] for pos in external_positions)
            portfolio_state = {"positions": managed_positions, "external_positions": external_positions,
                               "net_pnl": open_pnl, "external_pnl": external_pnl, "source": "gate"}
            equity = {
                "initial": initial_capital, "realized": None, "unrealized": open_pnl,
                "external_unrealized": external_pnl, "current": available, "available": available, "live": True,
                "position_margin": sum(pos["margin"] for pos in managed_positions),
                "external_position_margin": sum(pos["margin"] for pos in external_positions),
                "reported_total": float(account.get("total") or 0),
            }
        except Exception as exc:
            logger.error(f"Gate dashboard data unavailable: {exc}")
            reconciliation_issues = ["Gate data unavailable"]
            portfolio_state = {"positions": [], "net_pnl": 0.0, "source": "unavailable"}
            equity = {"initial": initial_capital, "realized": None, "unrealized": None,
                      "current": None, "available": None, "live": True}

    return {
        "type": "state",
        "timestamp": now_iso(),
        "bot_status": APP_STATE.get("status"),
        "market": market_data,
        "equity": equity,
        "reconciliation_issues": reconciliation_issues,
        "top_scores": [
            {"symbol": s, "direction": d, "score": sc}
            for s, d, sc in (selector.top_scores[:5] if selector else [])
        ],
        "min_entry_score": APP_STATE["settings"].min_entry_score if APP_STATE.get("settings") else 80,
        "portfolio": portfolio_state,
        "trades": closed_trades,
        "metrics": metrics_data,
        "health": {
            "kill_switch": health_status.kill_switch if health_status else False,
            "data_stale": health_status.data_stale if health_status else True,
            "ws_connected": health_status.ws_connected if health_status else False,
        } if health_status else None,
    }


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
