"""Offline replay backtest.

Reuses the real scorer/risk functions over the 1m candles and market
snapshots already stored in SQLite. Read-only against the database —
safe to run while the bot is trading.

Usage:
    venv\\Scripts\\python -m backtest.replay [--score 55] [--csv out.csv]

Differences vs live (documented, acceptable for parameter comparison):
- trade_flow (BSR/CVD) not persisted historically -> treated as neutral
- order book depth/imbalance comes from the nearest market_snapshot row
- fill at candle close + spread snapshot; fees = real taker 0.05%/side
"""
import argparse
import bisect
import csv
import logging
import os
import sqlite3
import sys
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

sys.path.insert(0, "src")

from config import Settings  # noqa: E402
from exchange.contracts import PerpContract  # noqa: E402
from features.btc_regime import BTCRegimeTracker  # noqa: E402
from features.technical import compute_indicators, ema  # noqa: E402
from features.volatility import compute_volatility_features  # noqa: E402
from features.volume import compute_volume_features  # noqa: E402
from risk.position_size import calculate_position_size  # noqa: E402
from risk.stop import calculate_stop  # noqa: E402
from risk.targets import calculate_targets  # noqa: E402
from strategy.scorer import LongShortScorer  # noqa: E402

logger = logging.getLogger("backtest")

TAKER_FEE = 0.0005  # Gate taker 0.05% each side
SCAN_STEP = 5       # evaluate every 5 candles (~ live scan cadence)
WARMUP = 200        # candles needed before indicators are reliable


# ---------------------------------------------------------------- data load

def load_candles(conn: sqlite3.Connection) -> dict[str, pd.DataFrame]:
    frames: dict[str, list] = {}
    for sym, ts, o, h, l, c, v in conn.execute(
        "SELECT contract, timestamp, open, high, low, close, volume "
        "FROM candles WHERE interval='1m' ORDER BY contract, timestamp"
    ):
        frames.setdefault(sym, []).append((ts, o, h, l, c, v))
    out = {}
    for sym, rows in frames.items():
        df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
        df = df.drop_duplicates("timestamp").set_index("timestamp").sort_index()
        out[sym] = df
    return out


def load_snapshots(conn: sqlite3.Connection) -> dict[str, tuple[list, list]]:
    """{sym: ([timestamps], [rows])} sorted by ts for bisect lookups."""
    per_sym: dict[str, list] = {}
    for row in conn.execute(
        "SELECT contract, timestamp, obi, spread_pct, bid_depth_01, ask_depth_01,"
        "       volume_24h, funding_rate, open_interest"
        " FROM market_snapshots ORDER BY contract, timestamp"
    ):
        per_sym.setdefault(row[0], []).append(row)
    return {
        s: ([r[1] for r in rows], rows)
        for s, rows in per_sym.items()
    }


def load_contracts(conn: sqlite3.Connection) -> dict[str, PerpContract]:
    out = {}
    for r in conn.execute(
        "SELECT name, quanto_multiplier, order_size_min, order_size_step,"
        "       volume_24h_usd, is_reference_only FROM contracts"
    ):
        name, quanto, sz_min, sz_step, vol24, ref = r
        out[name] = PerpContract(
            name=name,
            quanto_multiplier=quanto or 0.0,
            order_size_min=int(sz_min or 1),
            order_size_max=0,
            order_size_step=int(sz_step) if sz_step else 1,
            volume_24h_usd=vol24 or 0.0,
            is_reference_only=bool(ref),
            funding_rate=0.0,
            mark_type="",
            underlying="",
            is_delisting=False,
            leverage_min="1",
            leverage_max="100",
        )
    return out


def nearest_snapshot(lookup: dict, sym: str, ts: float) -> dict | None:
    entry = lookup.get(sym)
    if not entry:
        return None
    ts_list, rows = entry
    i = bisect.bisect_right(ts_list, ts) - 1
    if i < 0:
        return None
    r = rows[i]
    return {
        "obi": r[2] or 0.5,
        "spread_pct": r[3] or 0.0,
        "bid_depth_01": r[4] or 0.0,
        "ask_depth_01": r[5] or 0.0,
        "volume_24h": r[6] or 0.0,
        "funding_rate": r[7] or 0.0,
        "open_interest": r[8] or 0.0,
    }


# ---------------------------------------------------------------- simulation

@dataclass
class SimPosition:
    symbol: str
    direction: str
    entry_ts: int
    entry_price: float
    size: float
    margin: float
    stop_price: float
    tp1: float
    entry_fee: float
    quanto: float
    score: float


@dataclass
class SimResult:
    trades: list[dict] = field(default_factory=list)
    equity_curve: list[float] = field(default_factory=list)


def btc_regime_at(btc_df: pd.DataFrame, ts: int) -> str:
    win = btc_df.loc[:ts].tail(200)
    if len(win) < 100:
        return "NEUTRAL"
    ind = compute_indicators(win)
    ema50 = ema(win["close"], 50).iloc[-1]
    last_close = win["close"].iloc[-1]
    adx_v, rsi_v, atr_p = ind.get("adx", 0), ind.get("rsi14", 50), ind.get("atr_pct", 0)
    if atr_p > 2.0:
        return "HIGH_VOLATILITY"
    if adx_v > 25:
        if last_close > ema50 and rsi_v > 50:
            return "BULLISH"
        if last_close < ema50 and rsi_v < 50:
            return "BEARISH"
    return "NEUTRAL"


def evaluate_symbol(sym, df_slice, snap, settings, scorer, contract, oi_delta_5m):
    if len(df_slice) < 60 or not contract or contract.is_reference_only:
        return None
    tech = compute_indicators(df_slice)
    vol = compute_volume_features(df_slice)
    vol_feat = compute_volatility_features(
        df_slice, settings.min_atr_pct, settings.max_atr_pct
    )
    snap = snap or {}
    price = float(df_slice["close"].iloc[-1])
    volume_ok = (snap.get("volume_24h") or 1e9) >= settings.min_24h_volume_usd
    spread_ok = (snap.get("spread_pct") or 0.0) <= settings.max_spread_pct

    data = {
        "symbol": sym,
        **tech,
        **vol,
        **vol_feat,
        "close": price,
        "buy_sell_ratio": 0.5,        # flow not persisted -> neutral
        "cvd_slope": 0.0,
        "oi_delta_5m": oi_delta_5m,
        "funding_rate": snap.get("funding_rate") or 0.0,
        "obi": snap.get("obi", 0.5),
        "spread_pct": snap.get("spread_pct") or 0.0,
        "liquidity_passed": volume_ok and spread_ok,
        "liquidity_reason": "",
    }
    long_score, short_score = scorer.score_symbol(sym, data)
    direction = "LONG" if long_score >= short_score else "SHORT"
    score = max(long_score, short_score)
    if score < settings.min_entry_score or not data["liquidity_passed"]:
        return None
    if not vol_feat["volatility_acceptable"]:
        return None
    return {"data": data, "direction": direction, "score": score, "price": price}


def snapshot_db(db_path: str, copy_path: str):
    """Copy the live DB via SQLite backup API — waits on locks safely."""
    src = sqlite3.connect(db_path, timeout=60)
    dst = sqlite3.connect(copy_path)
    src.backup(dst)
    dst.close()
    src.close()
    return copy_path


def run_backtest(settings: Settings, db_path: str, max_positions: int,
                 csv_path: str | None, tp_mult: float = 1.0):
    copy_path = f"{db_path}.btsnapshot.{os.getpid()}"
    logger.info("Snapshotting DB (won't block live bot)...")
    snapshot_db(db_path, copy_path)
    conn = sqlite3.connect(copy_path)
    candles = load_candles(conn)
    snaps = load_snapshots(conn)
    contracts = load_contracts(conn)
    conn.close()
    os.remove(copy_path)

    symbols = [s for s in candles if s != "BTC_USDT" and len(candles[s]) > WARMUP]
    btc = candles.get("BTC_USDT")
    logger.info(f"{len(symbols)} symbols, {sum(len(d) for d in candles.values())} candles")

    regime = BTCRegimeTracker()
    scorer = LongShortScorer(settings, regime)
    res = SimResult()
    positions: list[SimPosition] = []
    cooldown_until = 0
    capital = settings.total_capital_usd
    realized = 0.0

    # union timeline of all candle timestamps
    timeline = sorted({ts for df in candles.values() for ts in df.index})
    oi_hist: dict[str, list[tuple[int, float]]] = {}

    def candle_at(sym, ts):
        df = candles.get(sym)
        if df is None or ts not in df.index:
            return None
        return df.loc[ts]

    def unrealized(pos, price):
        sign = 1 if pos.direction == "LONG" else -1
        return sign * (price - pos.entry_price) * pos.size * pos.quanto

    def close_pos(pos, price, ts, reason):
        nonlocal realized
        notional_exit = pos.size * price * pos.quanto
        exit_fee = abs(notional_exit) * TAKER_FEE
        gross = unrealized(pos, price)
        net = gross - pos.entry_fee - exit_fee
        realized += net
        res.trades.append({
            "symbol": pos.symbol, "direction": pos.direction,
            "entry_ts": pos.entry_ts, "exit_ts": ts,
            "entry_price": pos.entry_price, "exit_price": price,
            "size": pos.size, "margin": pos.margin, "score": pos.score,
            "gross_pnl": gross, "fees": pos.entry_fee + exit_fee,
            "net_pnl": net, "close_reason": reason,
        })
        positions.remove(pos)

    for ts in timeline:
        # ---------- exits first (per-candle, like live loop) ----------
        for pos in positions[:]:
            c = candle_at(pos.symbol, ts)
            if c is None:
                continue
            lo, hi, cl = c["low"], c["high"], c["close"]
            reason, exit_price = None, None
            if pos.direction == "LONG":
                if lo <= pos.stop_price:
                    reason, exit_price = "stop_loss", pos.stop_price
                elif hi >= pos.tp1:
                    reason, exit_price = "take_profit_1", pos.tp1
            else:
                if hi >= pos.stop_price:
                    reason, exit_price = "stop_loss", pos.stop_price
                elif lo <= pos.tp1:
                    reason, exit_price = "take_profit_1", pos.tp1
            if reason is None and unrealized(pos, cl) <= -settings.max_position_loss_usd:
                reason, exit_price = "max_position_loss", cl
            if reason is None and ts - pos.entry_ts >= settings.max_position_duration_minutes * 60:
                reason, exit_price = "max_duration", cl
            if reason:
                close_pos(pos, exit_price, ts, reason)

        # portfolio-level TP/SL on current marks
        if positions:
            def mark(p):
                c = candle_at(p.symbol, ts)
                return float(c["close"]) if c is not None else p.entry_price

            port_pnl = sum(unrealized(p, mark(p)) for p in positions)
            if port_pnl >= settings.portfolio_take_profit_usd:
                for p in positions[:]:
                    close_pos(p, mark(p), ts, "portfolio_take_profit")
                cooldown_until = ts + settings.profit_cooldown_seconds
            elif port_pnl <= -settings.max_portfolio_loss_usd:
                for p in positions[:]:
                    close_pos(p, mark(p), ts, "portfolio_stop_loss")
                cooldown_until = ts + settings.loss_cooldown_seconds

        res.equity_curve.append(capital + realized)

        # ---------- scan every SCAN_STEP candles ----------
        if ts % (60 * SCAN_STEP) != 0 or ts < cooldown_until:
            continue
        if len(positions) >= max_positions:
            continue
        # bankruptcy guard: no margin left to open in reality
        if capital + realized < settings.margin_per_position_usd:
            continue

        if btc is not None:
            regime.update({"regime": btc_regime_at(btc, ts)})

        candidates = []
        for sym in symbols:
            df_slice = candles[sym].loc[:ts].tail(WARMUP)
            if len(df_slice) < 60:
                continue
            snap = nearest_snapshot(snaps, sym, ts)
            # OI delta over 5min from snapshot history
            oi_now = (snap or {}).get("open_interest") or 0.0
            hist = oi_hist.setdefault(sym, [])
            hist.append((ts, oi_now))
            while hist and hist[0][0] < ts - 3600:
                hist.pop(0)
            oi_5m_ago = next((o for t, o in reversed(hist) if t <= ts - 300), hist[0][1] if hist else 0)
            oi_delta = (oi_now - oi_5m_ago) if oi_now and oi_5m_ago else 0.0

            sig = evaluate_symbol(sym, df_slice, snap, settings, scorer,
                                  contracts.get(sym), oi_delta)
            if sig:
                candidates.append(sig | {"symbol": sym})

        candidates.sort(key=lambda c: c["score"], reverse=True)
        for sig in candidates[: max_positions - len(positions)]:
            contract = contracts[sig["symbol"]]
            price = sig["price"]
            stop = calculate_stop(sig["data"], sig["direction"], settings)
            tp1, _, _ = calculate_targets(
                price, stop, sig["direction"], sig["data"],
                min_move_pct=settings.min_take_profit_pct,
            )
            if tp_mult != 1.0:
                tp1 = price + (tp1 - price) * tp_mult
            step = contract.order_size_step or 1
            size, margin, _ = calculate_position_size(
                settings.margin_per_position_usd, settings.default_leverage,
                contract, price, stop, sig["direction"],
            )
            if size <= 0 or margin <= 0 or stop <= 0:
                continue
            notional = size * price * contract.quanto_multiplier
            positions.append(SimPosition(
                symbol=sig["symbol"], direction=sig["direction"], entry_ts=ts,
                entry_price=price, size=size, margin=margin,
                stop_price=stop, tp1=tp1,
                entry_fee=abs(notional) * TAKER_FEE,
                quanto=contract.quanto_multiplier, score=sig["score"],
            ))

    # force-close anything still open at last price
    for pos in positions[:]:
        df = candles[pos.symbol]
        close_pos(pos, float(df["close"].iloc[-1]), int(df.index[-1]), "end_of_data")

    report(res, capital, symbols)
    if csv_path:
        write_csv(res, csv_path)


def report(res: SimResult, capital: float, symbols: list[str]):
    trades = res.trades
    wins = [t for t in trades if t["net_pnl"] > 0]
    losses = [t for t in trades if t["net_pnl"] <= 0]
    gross_profit = sum(t["net_pnl"] for t in wins)
    gross_loss = sum(t["net_pnl"] for t in losses)
    net = gross_profit + gross_loss
    pf = abs(gross_profit / gross_loss) if gross_loss else float("inf")
    eq = res.equity_curve
    peak, max_dd = capital, 0.0
    for e in eq:
        peak = max(peak, e)
        max_dd = max(max_dd, peak - e)

    print("\n" + "=" * 56)
    print(f"BACKTEST RESULTS  ({len(symbols)} symbols, capital ${capital:.0f})")
    print("=" * 56)
    print(f"Trades:        {len(trades)}")
    print(f"Win rate:      {len(wins)/len(trades)*100:.1f}%" if trades else "Win rate:      -")
    print(f"Gross profit:  +${gross_profit:.2f}")
    print(f"Gross loss:    ${gross_loss:.2f}")
    print(f"Net PnL:       ${net:+.2f}  ({net/capital*100:+.1f}%)")
    print(f"Profit factor: {pf:.2f}")
    print(f"Avg win:       ${gross_profit/len(wins):.3f}" if wins else "Avg win:       -")
    print(f"Avg loss:      ${gross_loss/len(losses):.3f}" if losses else "Avg loss:      -")
    print(f"Max drawdown:  ${max_dd:.2f}")
    print(f"Total fees:    ${sum(t['fees'] for t in trades):.2f}")

    by_reason: dict[str, list] = {}
    for t in trades:
        by_reason.setdefault(t["close_reason"], []).append(t["net_pnl"])
    print("\nBy close reason:")
    for r, pnls in sorted(by_reason.items(), key=lambda x: sum(x[1]), reverse=True):
        print(f"  {r:22s} n={len(pnls):3d}  net=${sum(pnls):+.2f}")

    by_sym: dict[str, list] = {}
    for t in trades:
        by_sym.setdefault(t["symbol"], []).append(t["net_pnl"])
    print("\nTop 5 symbols:")
    for s, pnls in sorted(by_sym.items(), key=lambda x: sum(x[1]), reverse=True)[:5]:
        print(f"  {s:15s} n={len(pnls):3d}  net=${sum(pnls):+.2f}")
    print("Worst 5 symbols:")
    for s, pnls in sorted(by_sym.items(), key=lambda x: sum(x[1]))[:5]:
        print(f"  {s:15s} n={len(pnls):3d}  net=${sum(pnls):+.2f}")


def write_csv(res: SimResult, path: str):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(res.trades[0].keys()))
        w.writeheader()
        w.writerows(res.trades)
    print(f"\nTrades saved to {path}")


def main():
    parser = argparse.ArgumentParser(description="Replay backtest over stored candles")
    parser.add_argument("--db", default="data/trading.db")
    parser.add_argument("--score", type=float, default=None, help="override MIN_ENTRY_SCORE")
    parser.add_argument("--positions", type=int, default=None, help="override MAX_POSITIONS")
    parser.add_argument("--csv", default=None, help="save trades to CSV")
    parser.add_argument("--tp-mult", type=float, default=1.0,
                        help="scale TP1 distance (default 1.0 = 1x ATR)")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(levelname)s %(message)s")
    settings = Settings()
    if args.score is not None:
        settings.min_entry_score = args.score
    max_positions = args.positions or settings.max_positions
    print(f"min_entry_score={settings.min_entry_score} max_positions={max_positions} tp_mult={args.tp_mult}")
    run_backtest(settings, args.db, max_positions, args.csv, tp_mult=args.tp_mult)


if __name__ == "__main__":
    main()
