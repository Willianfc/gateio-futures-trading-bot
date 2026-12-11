import asyncio
import json
import logging
import signal
import sys
from datetime import datetime, timezone
from pathlib import Path

import uvicorn

from api.server import APP_STATE, create_app
from config import Settings
from exchange.contracts import ContractDiscovery
from exchange.gate_rest import GateRestClient
from exchange.gate_ws import GateWebSocketClient
from execution.gate_live import GateLiveBroker
from execution.paper import PaperBroker
from risk.portfolio import PositionSnapshot
from features.btc_regime import BTCRegimeTracker
from features.derivatives import DerivativesStore
from market.candles import Candle, CandleStore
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

# Windows console is cp1252 — symbols like 龙虾_USDT crash the StreamHandler.
try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(Path("logs/bot.log"), encoding="utf-8"),
    ],
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("bot")


async def bootstrap():
    Path("data").mkdir(exist_ok=True)
    Path("logs").mkdir(exist_ok=True)

    settings = Settings()
    logging.getLogger().setLevel(getattr(logging, settings.log_level))

    # Database
    db = Database(settings)
    await db.connect()
    repo = Repository(db)

    # Gate REST
    rest = GateRestClient(settings)

    # Contract discovery
    discovery = ContractDiscovery(rest, settings)
    contracts = await discovery.refresh()
    tradeable = await discovery.get_tradeable()
    await repo.save_contracts([c.__dict__ for c in contracts.values()])
    whitelist = settings.symbol_whitelist_list
    if whitelist:
        logger.info(f"Symbol whitelist active: {len(whitelist)} pairs configured")
    logger.info(f"Discovered {len(contracts)} contracts ({len(tradeable)} tradeable)")

    # Telegram
    telegram = TelegramNotifier(settings)

    # Market state + WebSocket
    market = MarketStateManager(settings)
    ws = GateWebSocketClient()
    ws.on("futures.candlesticks", market.handle_candlesticks)
    ws.on("futures.trades", market.handle_trades)
    ws.on("futures.book_ticker", market.handle_book_ticker)
    ws.on("futures.order_book_update", market.handle_order_book_update)
    ws.on("futures.contract_stats", market.handle_contract_stats)

    derivatives = DerivativesStore()

    async def on_contract_stats(msg):
        await market.handle_contract_stats(msg)
        result = msg.get("result", {})
        sym = msg.get("s") or (msg.get("payload", [None, None])[-1] if isinstance(msg.get("payload"), list) else None)
        if sym:
            await derivatives.update(sym, result, asyncio.get_event_loop().time())

    # Attach OI tracking
    ws.on("futures.contract_stats", on_contract_stats)

    # Track whitelist symbols if configured, else top 30 by 24h volume
    whitelist = settings.symbol_whitelist_list
    if whitelist:
        symbols_to_track = [s for s in whitelist if s in tradeable]
        logger.info(f"Tracking {len(symbols_to_track)} whitelisted symbols")
    else:
        sorted_contracts = sorted(tradeable.values(), key=lambda c: c.volume_24h_usd, reverse=True)
        symbols_to_track = [c.name for c in sorted_contracts[:30]]
    # Always include BTC as reference
    if "BTC_USDT" in contracts and "BTC_USDT" not in symbols_to_track:
        symbols_to_track.insert(0, "BTC_USDT")

    await load_historical_candles(rest, market, symbols_to_track, repo)

    # Subscribe WebSocket
    ws_task = asyncio.create_task(ws.connect())
    await asyncio.sleep(2)  # wait connection
    for sym in symbols_to_track:
        await ws.subscribe_candles(sym, "1m")
        await ws.subscribe_trades(sym)
        await ws.subscribe_book_ticker(sym)
        await ws.subscribe_order_book_update(sym, "100ms", "20")
        await ws.subscribe_contract_stats(sym)

    # Order book snapshots + resync hook for gap recovery
    async def resync_order_book(symbol: str):
        try:
            data = await rest.get_order_book(symbol, limit=100)
            state = await market.ensure_symbol(symbol)
            state.orderbook.snapshot(data)
            logger.info(f"Order book resynced for {symbol}")
        except Exception as exc:
            logger.warning(f"Resync failed for {symbol}: {exc}")

    market.book_resync = resync_order_book
    await build_order_book_snapshots(rest, market, symbols_to_track)

    # Broker selection
    if settings.live_trading:
        logger.critical("LIVE TRADING ENABLED")
        broker = GateLiveBroker(settings, rest, contracts)
        try:
            await broker.recover_positions(await repo.get_open_positions())
        except Exception as exc:
            logger.error(f"Exchange position check unavailable at startup: {exc}")
            broker.reconciliation_blocked = True
    else:
        logger.info("PAPER TRADING ENABLED")
        broker = PaperBroker(settings, contracts)
        await broker.recover_positions(await repo.get_open_positions())

    # Portfolio & strategy
    portfolio = PortfolioManager(settings, broker, repo, contracts)
    # Restore recovered paper positions into the risk tracker so
    # portfolio TP/SL and individual loss caps keep applying
    for rp in await broker.get_open_positions():
        if rp.get("db_id") is None and str(rp.get("id", "")).startswith("recovered_"):
            rp["mode"] = "live" if settings.live_trading else "paper"
            rp["db_id"] = await repo.open_position(rp)
        portfolio.risk.add_position(PositionSnapshot(
            symbol=rp["contract"],
            direction=rp["direction"],
            size=rp["size"],
            entry_price=rp["entry_price"],
            current_price=rp["entry_price"],
            margin=rp["margin"],
            leverage=rp["leverage"],
        ))
    cycle_manager = CycleManager(settings, repo)
    btc_regime = BTCRegimeTracker()
    scorer = LongShortScorer(settings, btc_regime)
    selector = CandidateSelector(settings, market, scorer, derivatives, contracts)

    # Health
    health = HealthMonitor(ws)
    metrics = MetricsCollector(repo, live=settings.live_trading)

    APP_STATE.update({
        "settings": settings,
        "market": market,
        "selector": selector,
        "portfolio": portfolio,
        "cycle": cycle_manager,
        "health": health,
        "metrics": metrics,
        "telegram": telegram,
        "broker": broker,
        "ws": ws,
        "rest": rest,
        "repo": repo,
        "btc_regime": btc_regime,
        "contracts": contracts,
    })

    # Main trading loop
    bot_task = asyncio.create_task(
        trading_loop(settings, market, selector, portfolio, cycle_manager, health, metrics, telegram, contracts, btc_regime, repo, rest)
    )

    # API server
    app = create_app(settings, market, selector, portfolio, cycle_manager, health, metrics, telegram, broker)
    config = uvicorn.Config(app, host=settings.api_host, port=settings.api_port, log_level="warning")
    server = uvicorn.Server(config)
    server_task = asyncio.create_task(server.serve())

    # Graceful shutdown
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, lambda: asyncio.create_task(shutdown(server, ws, db)))
        except NotImplementedError:
            pass

    try:
        await asyncio.gather(bot_task, server_task, ws_task)
    except asyncio.CancelledError:
        pass
    finally:
        await shutdown(server, ws, db)


async def load_historical_candles(rest, market, symbols, repo=None, limit: int = 200):
    server_time = await rest.get_server_time()
    clock_offset = 0
    if server_time:
        local_now = int(__import__("time").time())
        clock_offset = server_time - local_now
        logger.info(f"Server time offset: {clock_offset}s")
    else:
        logger.warning("Could not fetch server time; using local clock")

    for sym in symbols:
        try:
            interval_seconds = 60
            now = int(__import__("time").time()) + clock_offset
            to_ts = now
            from_ts = to_ts - limit * interval_seconds
            data = await rest.get_candles(sym, interval="1m", limit=limit, from_ts=from_ts, to_ts=to_ts)
            store = CandleStore(500)
            candles = []
            for c in data:
                if isinstance(c, dict) and "t" in c:
                    candles.append(Candle(
                        timestamp=int(c["t"]),
                        open=float(c.get("o", 0)),
                        high=float(c.get("h", 0)),
                        low=float(c.get("l", 0)),
                        close=float(c.get("c", 0)),
                        volume=float(c.get("v", 0)),
                    ))
                elif isinstance(c, (list, tuple)) and len(c) >= 6:
                    candles.append(Candle(
                        timestamp=int(c[0]),
                        open=float(c[1]),
                        high=float(c[2]),
                        low=float(c[3]),
                        close=float(c[4]),
                        volume=float(c[5]),
                    ))
            store.add_many(candles)
            state = await market.ensure_symbol(sym)
            state.candles["1m"] = store
            if repo and candles:
                await repo.save_candles(
                    sym,
                    "1m",
                    [[c.timestamp, c.open, c.high, c.low, c.close, c.volume, c.quote_volume] for c in candles],
                )
            logger.info(f"Loaded {len(candles)} candles for {sym}")
        except Exception as exc:
            logger.warning(f"Failed to load candles for {sym}: {exc}")


async def build_order_book_snapshots(rest, market, symbols):
    for sym in symbols:
        try:
            data = await rest.get_order_book(sym, limit=100)
            state = await market.ensure_symbol(sym)
            state.orderbook.snapshot(data)
            logger.debug(f"Order book snapshot loaded for {sym}")
        except Exception as exc:
            logger.warning(f"Failed to load order book for {sym}: {exc}")


async def trading_loop(
    settings,
    market,
    selector,
    portfolio,
    cycle_manager,
    health,
    metrics,
    telegram,
    contracts,
    btc_regime,
    repo,
    rest,
):
    APP_STATE["status"] = "SCANNING"
    last_scan = 0.0
    last_persist = 0.0
    last_ticker_poll = 0.0
    ticker_poll_interval = 10.0  # one REST call covers all symbols
    persist_interval = 60.0  # flush candles + portfolio snapshot every 60s
    scan_interval = 5.0
    cycle_open_positions = False
    kill_switch_logged = False
    last_error_alert = 0.0
    last_reconciliation_issues: list[str] = []
    consecutive_losses = 0
    entry_halt_latched: str | None = None
    entry_halt_logged = False
    exchange_available: float | None = None
    last_excursion_flush = 0.0

    while True:
        try:
            now = asyncio.get_event_loop().time()
            snapshots = await market.snapshot()

            # Check health / kill switch
            status = await health.status()
            if status.kill_switch:
                APP_STATE["status"] = "KILL_SWITCH"
                if not kill_switch_logged:
                    kill_switch_logged = True
                    await repo.log_event("WARNING", "kill_switch", "Kill switch activated", {"reason": "health check"})
                await asyncio.sleep(5)
                continue
            kill_switch_logged = False

            # Poll tickers (1 request -> mark_price, last, funding, OI, vol24h for all)
            if now - last_ticker_poll >= ticker_poll_interval:
                last_ticker_poll = now
                try:
                    tickers = await rest.get_tickers()
                    tracked = set(market.states.keys())
                    for t in tickers:
                        sym = t.get("contract")
                        if sym in tracked:
                            market.states[sym].stats.update_from_ticker(t, now)
                            await selector.derivatives.update(sym, {
                                "open_interest": t.get("total_size"),
                                "funding_rate": t.get("funding_rate"),
                            }, now)
                except Exception as exc:
                    logger.warning(f"Ticker poll failed: {exc}")

            # Update BTC regime if data available
            await update_btc_regime(market, btc_regime)

            # Update portfolio prices
            prices = {s: sn["last_price"] or sn["mark_price"] or sn["best_ask"] for s, sn in snapshots.items()}
            if isinstance(portfolio.broker, PaperBroker):
                await portfolio.broker.update_prices(prices)
                await portfolio.broker.update_book_prices(snapshots)
            elif hasattr(portfolio.broker, "update_prices"):
                await portfolio.broker.update_prices(prices)

            await portfolio.refresh(prices)
            reconciliation_issues: list[str] = []
            if isinstance(portfolio.broker, GateLiveBroker):
                try:
                    exchange = await portfolio.broker.exchange_snapshot()
                    try:
                        exchange_available = float(exchange.get("account", {}).get("available") or 0)
                    except (TypeError, ValueError):
                        exchange_available = None
                    saved = await repo.get_open_positions()
                    reconciliation_issues = portfolio.broker.reconciliation_issues(exchange, saved)
                    portfolio.broker.suspended_symbols = set(reconciliation_issues)
                    if reconciliation_issues:
                        portfolio.broker.reconciliation_blocked = True
                    elif portfolio.broker.reconciliation_blocked:
                        reconciliation_issues = ["Reinicio manual necessario apos reconciliacao"]
                except Exception as exc:
                    logger.error(f"Exchange reconciliation unavailable: {exc}")
                    portfolio.broker.reconciliation_blocked = True
                    APP_STATE["status"] = "EXCHANGE_UNAVAILABLE"
                    APP_STATE["reconciliation_issues"] = ["Gate API unavailable"]
                    portfolio.broker.suspended_symbols = {p["contract"] for p in portfolio.positions}
                    await asyncio.sleep(scan_interval)
                    continue
                APP_STATE["reconciliation_issues"] = reconciliation_issues
                if reconciliation_issues != last_reconciliation_issues:
                    if reconciliation_issues:
                        logger.error(f"Exchange/local position mismatch: {reconciliation_issues}")
                        await repo.log_event("ERROR", "reconciliation_required", ", ".join(reconciliation_issues))
                        await telegram.send_error("RECONCILIATION REQUIRED", ", ".join(reconciliation_issues))
                    last_reconciliation_issues = reconciliation_issues

            # Check individual exits
            exits = await portfolio.check_exits(prices, telegram)
            for closed in exits:
                pos = closed.get("position", {})
                day_pnl = await repo.get_today_pnl() if repo else None
                await telegram.send_position_closed(pos, day_pnl=day_pnl)
                await repo.log_event("INFO", "position_closed", f"{pos.get('contract')} closed", pos)
                consecutive_losses = consecutive_losses + 1 if (closed.get("net_pnl") or 0) <= 0 else 0
            if (settings.max_consecutive_losses
                    and consecutive_losses >= settings.max_consecutive_losses
                    and entry_halt_latched is None):
                entry_halt_latched = f"{consecutive_losses} consecutive losing closes"

            # Persist excursion tracking even when the loop skips the scan
            # section (RECONCILIATION_REQUIRED / ENTRIES_HALTED) — otherwise
            # MFE/MAE only reaches the DB on close and is lost on crash.
            if now - last_excursion_flush >= persist_interval:
                last_excursion_flush = now
                try:
                    await portfolio.flush_excursions()
                except Exception as exc:
                    logger.warning(f"Excursion flush failed: {exc}")

            open_positions = await portfolio.broker.get_open_positions()
            if reconciliation_issues:
                APP_STATE["status"] = "RECONCILIATION_REQUIRED"
                await asyncio.sleep(scan_interval)
                continue

            # Global portfolio checks
            net_pnl = portfolio.net_pnl()
            if open_positions and (net_pnl >= settings.portfolio_take_profit_usd or net_pnl <= -settings.max_portfolio_loss_usd):
                reason = "portfolio_take_profit" if net_pnl >= settings.portfolio_take_profit_usd else "portfolio_stop_loss"
                APP_STATE["status"] = "EXITING"
                for pos in open_positions:
                    result = await portfolio.broker.close_position(pos, reason, prices.get(pos["contract"], pos.get("entry_price", 0)))
                    pos.update(result)
                    consecutive_losses = consecutive_losses + 1 if (result.get("net_pnl") or 0) <= 0 else 0
                    pos["close_reason"] = reason
                    portfolio.risk.remove_position(pos["contract"])
                    await portfolio.repository.close_position(pos.get("db_id") or pos.get("id"), {
                        "exit_price": result.get("exit_price", prices.get(pos["contract"], 0)),
                        "gross_pnl": result.get("gross_pnl", 0),
                        "fees": result.get("fees", 0),
                        "funding": result.get("funding", 0),
                        "net_pnl": result.get("net_pnl", 0),
                        "reason": reason,
                    })
                    day_pnl = await repo.get_today_pnl() if repo else None
                    await telegram.send_position_closed(pos, day_pnl=day_pnl)

                cycle_data = await cycle_manager.end(portfolio.broker.positions if hasattr(portfolio.broker, "positions") else [])
                await telegram.send_cycle_complete(cycle_data)
                await repo.log_event("INFO", "cycle_complete", f"Cycle ended net_pnl=${net_pnl:.3f}", cycle_data)
                APP_STATE["status"] = "SCANNING"
                cooldown = settings.profit_cooldown_seconds if net_pnl > 0 else settings.loss_cooldown_seconds
                logger.info(f"Cycle ended with PnL ${net_pnl:.3f}. Cooldown {cooldown}s")
                await asyncio.sleep(cooldown)
                continue

            if not open_positions:
                cycle_open_positions = False
                APP_STATE["status"] = "SCANNING"
            else:
                APP_STATE["status"] = "POSITION_ACTIVE"
                await asyncio.sleep(scan_interval)
                continue

            # Entry halt: blocks NEW entries only. Stop/trailing/portfolio
            # exits above keep running while halted.
            entry_halt_reason = entry_halt_latched
            if (entry_halt_reason is None
                    and settings.kill_switch_min_available_usd > 0
                    and exchange_available is not None
                    and exchange_available < settings.kill_switch_min_available_usd):
                entry_halt_reason = (
                    f"Gate available {exchange_available:.2f} USDT < "
                    f"{settings.kill_switch_min_available_usd:.2f}"
                )
            if entry_halt_reason:
                APP_STATE["status"] = "ENTRIES_HALTED"
                if not entry_halt_logged:
                    entry_halt_logged = True
                    logger.error(f"Entries halted: {entry_halt_reason}")
                    await repo.log_event("WARNING", "entries_halted", entry_halt_reason)
                    await telegram.send_error("ENTRIES HALTED", entry_halt_reason)
                await asyncio.sleep(scan_interval)
                continue
            entry_halt_logged = False

            # Scan for signals
            if now - last_scan < scan_interval:
                await asyncio.sleep(1)
                continue

            last_scan = now
            APP_STATE["last_scan"] = datetime.now(timezone.utc).isoformat()
            signals = await selector.select(settings.max_positions)

            # Visibility: log top scores each scan
            if selector.top_scores:
                top = ", ".join(f"{s}:{d}:{sc:.0f}" for s, d, sc in selector.top_scores[:3])
                logger.info(f"Scan | regime={btc_regime.regime} | top: {top}")

            # Persist market snapshots for every tracked symbol (AI training data)
            try:
                rows = []
                for sym, snap in snapshots.items():
                    ls, ss = selector.score_map.get(sym, (0.0, 0.0))
                    rows.append({
                        "contract": sym,
                        "mark_price": snap.get("mark_price") or 0.0,
                        "last_price": snap.get("last_price") or 0.0,
                        "bid": snap.get("best_bid") or 0.0,
                        "ask": snap.get("best_ask") or 0.0,
                        "spread_pct": snap.get("spread_pct") or 0.0,
                        "obi": snap.get("obi") or 0.5,
                        "bid_depth_01": snap.get("bid_depth_01") or 0.0,
                        "ask_depth_01": snap.get("ask_depth_01") or 0.0,
                        "volume_24h": snap.get("volume_24h") or 0.0,
                        "funding_rate": snap.get("funding_rate") or 0.0,
                        "open_interest": snap.get("open_interest") or 0.0,
                        "long_score": float(ls),
                        "short_score": float(ss),
                    })
                await repo.save_market_snapshots_bulk(rows)
            except Exception as exc:
                logger.warning(f"Snapshot persist failed: {exc}")

            # Periodic flush: latest candles + portfolio snapshot + excursions
            if now - last_persist >= persist_interval:
                last_persist = now
                try:
                    await portfolio.flush_excursions()
                    for sym, state in market.states.items():
                        store = state.candles.get("1m")
                        if store:
                            recent = store.list(3)
                            await repo.save_candles(sym, "1m", [
                                [c.timestamp, c.open, c.high, c.low, c.close, c.volume, c.quote_volume]
                                for c in recent
                            ])
                    await repo.save_portfolio_snapshot({
                        "total_capital": settings.total_capital_usd,
                        "available_margin": settings.total_capital_usd - sum(p.get("margin", 0) for p in open_positions),
                        "open_positions": len(open_positions),
                        "unrealized_pnl": portfolio.net_pnl(),
                        "realized_pnl": sum(p.get("realized_pnl", 0) or 0 for p in open_positions),
                        "fees_paid": getattr(portfolio.broker, "fees_total", 0.0),
                        "funding_paid": 0.0,
                    })
                except Exception as exc:
                    logger.warning(f"Periodic persist failed: {exc}")

            if signals:
                APP_STATE["status"] = "OPENING"
                await cycle_manager.start()
                for sig in signals[: settings.max_positions]:
                    result = await portfolio.open_from_signal(sig, telegram)
                    if result and result.get("status") == "filled":
                        logger.info(f"Opened {sig.direction.value} {sig.contract} @ {sig.entry_price}")
                        await repo.log_event("INFO", "position_opened", f"{sig.direction.value} {sig.contract}", sig.to_dict())
                    else:
                        logger.warning(f"Failed to open {sig.contract}: {result}")
                        await repo.log_event("WARNING", "open_failed", f"{sig.contract}", {"result": result})
                        await telegram.send_error(
                            "ORDER FAILED",
                            f"{sig.contract} {sig.direction.value} @ {sig.entry_price:.6f}\n{result}",
                        )
                cycle_open_positions = True

            await asyncio.sleep(1)
        except Exception as exc:
            logger.exception(f"Trading loop error: {exc}")
            health.record_api_error()
            try:
                await repo.log_event("ERROR", "loop_error", "trading_loop", {"error": str(exc)})
            except Exception:
                pass
            now = asyncio.get_event_loop().time()
            if now - last_error_alert > 120:
                last_error_alert = now
                await telegram.send_error("BOT LOOP ERROR", str(exc))
            await asyncio.sleep(5)


async def update_btc_regime(market, btc_regime):
    try:
        state = await market.ensure_symbol("BTC_USDT")
        candles_1m = state.candles.get("1m")
        if not candles_1m or len(candles_1m.list()) < 200:
            return

        import pandas as pd
        from features.technical import compute_indicators, ema

        df = pd.DataFrame([
            {"timestamp": c.timestamp, "open": c.open, "high": c.high, "low": c.low, "close": c.close, "volume": c.volume}
            for c in candles_1m.list(200)
        ])

        # Use 1m data to derive a simple regime. More sophisticated: build 1h/4h from 1m.
        indicators = compute_indicators(df)
        ema50 = ema(df["close"], 50).iloc[-1]
        last_close = df["close"].iloc[-1]
        adx = indicators.get("adx", 0)
        rsi = indicators.get("rsi14", 50)
        atr_pct = indicators.get("atr_pct", 0)

        regime = "NEUTRAL"
        if atr_pct > 2.0:
            regime = "HIGH_VOLATILITY"
        elif adx > 25:
            if last_close > ema50 and rsi > 50:
                regime = "BULLISH"
            elif last_close < ema50 and rsi < 50:
                regime = "BEARISH"

        btc_regime.update({"regime": regime, "timestamp": asyncio.get_event_loop().time()})
    except Exception as exc:
        logger.debug(f"BTC regime update error: {exc}")


async def shutdown(server, ws, db):
    logger.info("Shutting down...")
    try:
        server.should_exit = True
    except Exception:
        pass
    try:
        await ws.close()
    except Exception:
        pass
    try:
        await db.close()
    except Exception:
        pass


if __name__ == "__main__":
    try:
        asyncio.run(bootstrap())
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
