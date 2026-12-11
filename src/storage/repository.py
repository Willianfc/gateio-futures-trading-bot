import json
from datetime import datetime, timezone
from typing import Any

from config import Settings

from .database import Database


def now_ts() -> float:
    return datetime.now(timezone.utc).timestamp()


def _json_default(obj: Any):
    # numpy types (bool_, int64, float64...) leak into signal metadata from
    # pandas/numpy feature computation and are not JSON-serializable
    try:
        import numpy as np
        if isinstance(obj, np.bool_):
            return bool(obj)
        if isinstance(obj, np.integer):
            return int(obj)
        if isinstance(obj, np.floating):
            return float(obj)
        if isinstance(obj, np.ndarray):
            return obj.tolist()
    except ImportError:
        pass
    return str(obj)


class Repository:
    def __init__(self, db: Database):
        self.db = db

    # Contracts
    async def save_contracts(self, contracts: list[dict[str, Any]]):
        rows = [
            (
                c["name"],
                c.get("underlying", ""),
                c["quanto_multiplier"],
                c["order_size_min"],
                c["order_size_max"],
                c["order_size_step"],
                c.get("mark_type", ""),
                c.get("leverage_min", "1"),
                c.get("leverage_max", "1"),
                c["funding_rate"],
                c["volume_24h_usd"],
                int(c["is_delisting"]),
                int(c["is_reference_only"]),
                c["created_at"].isoformat() if isinstance(c["created_at"], datetime) else c["created_at"],
                datetime.now(timezone.utc).isoformat(),
            )
            for c in contracts
        ]
        await self.db.conn.executemany(
            """
            INSERT OR REPLACE INTO contracts
            (name, underlying, quanto_multiplier, order_size_min, order_size_max,
             order_size_step, mark_type, leverage_min, leverage_max, funding_rate,
             volume_24h_usd, is_delisting, is_reference_only, created_at, last_updated)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        await self.db.conn.commit()

    async def load_contracts(self) -> list[dict[str, Any]]:
        return await self.db.fetchall("SELECT * FROM contracts ORDER BY volume_24h_usd DESC")

    # Candles
    async def save_candles(
        self,
        contract: str,
        interval: str,
        candles: list[list],
    ):
        rows = []
        for c in candles:
            ts, o, h, l, close, volume = c[:6]
            qv = c[6] if len(c) > 6 else volume
            rows.append((contract, interval, int(ts), float(o), float(h), float(l), float(close), float(volume), float(qv)))
        await self.db.conn.executemany(
            """
            INSERT OR REPLACE INTO candles
            (contract, interval, timestamp, open, high, low, close, volume, quote_volume)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        await self.db.conn.commit()

    async def get_candles(self, contract: str, interval: str, limit: int = 500) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            """
            SELECT * FROM candles
            WHERE contract = ? AND interval = ?
            ORDER BY timestamp DESC
            LIMIT ?
            """,
            (contract, interval, limit),
        )

    # Snapshots
    async def save_market_snapshot(self, contract: str, data: dict[str, Any]):
        await self.db.conn.execute(
            """
            INSERT INTO market_snapshots
            (timestamp, contract, mark_price, last_price, bid, ask, spread_pct, obi,
             bid_depth_01, ask_depth_01, volume_24h, funding_rate, open_interest,
             long_score, short_score)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now_ts(),
                contract,
                data.get("mark_price", 0.0),
                data.get("last_price", 0.0),
                data.get("bid", 0.0),
                data.get("ask", 0.0),
                data.get("spread_pct", 0.0),
                data.get("obi", 0.5),
                data.get("bid_depth_01", 0.0),
                data.get("ask_depth_01", 0.0),
                data.get("volume_24h", 0.0),
                data.get("funding_rate", 0.0),
                data.get("open_interest", 0.0),
                data.get("long_score", 0.0),
                data.get("short_score", 0.0),
            ),
        )
        await self.db.conn.commit()

    async def save_market_snapshots_bulk(self, rows: list[dict[str, Any]]):
        ts = now_ts()
        await self.db.conn.executemany(
            """
            INSERT INTO market_snapshots
            (timestamp, contract, mark_price, last_price, bid, ask, spread_pct, obi,
             bid_depth_01, ask_depth_01, volume_24h, funding_rate, open_interest,
             long_score, short_score)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    ts,
                    d.get("contract", ""),
                    d.get("mark_price", 0.0),
                    d.get("last_price", 0.0),
                    d.get("bid", 0.0),
                    d.get("ask", 0.0),
                    d.get("spread_pct", 0.0),
                    d.get("obi", 0.5),
                    d.get("bid_depth_01", 0.0),
                    d.get("ask_depth_01", 0.0),
                    d.get("volume_24h", 0.0),
                    d.get("funding_rate", 0.0),
                    d.get("open_interest", 0.0),
                    d.get("long_score", 0.0),
                    d.get("short_score", 0.0),
                )
                for d in rows
            ],
        )
        await self.db.conn.commit()

    async def get_latest_snapshots(self, limit: int = 100) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT * FROM market_snapshots ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        )

    # Signals
    async def save_signal(self, signal: dict[str, Any]) -> int:
        meta = signal.get("metadata", signal.get("extra", {}))
        cursor = await self.db.conn.execute(
            """
            INSERT INTO signals
            (timestamp, contract, direction, score, entry_price, stop_price, tp1, tp2, tp3,
             margin, leverage, size, expected_risk, expected_rr, btc_regime, metadata, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now_ts(),
                signal["contract"],
                signal["direction"],
                signal["score"],
                signal["entry_price"],
                signal["stop_price"],
                signal["tp1"],
                signal["tp2"],
                signal["tp3"],
                signal["margin"],
                signal["leverage"],
                signal["size"],
                signal["expected_risk"],
                signal["expected_rr"],
                signal["btc_regime"],
                json.dumps(meta, default=_json_default) if isinstance(meta, dict) else str(meta),
                signal.get("status", "pending"),
            ),
        )
        await self.db.conn.commit()
        return cursor.lastrowid

    async def update_signal_status(self, signal_id: int, status: str):
        await self.db.execute(
            "UPDATE signals SET status = ? WHERE id = ?",
            (status, signal_id),
        )

    # Orders
    async def save_order(self, order: dict[str, Any]) -> int:
        cursor = await self.db.conn.execute(
            """
            INSERT INTO orders
            (timestamp, signal_id, contract, side, size, price, order_type, external_id, status, error)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now_ts(),
                order.get("signal_id"),
                order["contract"],
                order["side"],
                order["size"],
                order["price"],
                order.get("order_type", "market"),
                order.get("external_id", ""),
                order.get("status", "pending"),
                order.get("error", ""),
            ),
        )
        await self.db.conn.commit()
        return cursor.lastrowid

    async def update_order_status(self, order_id: int, status: str, external_id: str = "", error: str = ""):
        await self.db.execute(
            "UPDATE orders SET status = ?, external_id = ?, error = ? WHERE id = ?",
            (status, external_id, error, order_id),
        )

    # Fills
    async def save_fill(self, fill: dict[str, Any]) -> int:
        cursor = await self.db.conn.execute(
            """
            INSERT INTO fills
            (timestamp, order_id, contract, side, size, price, fee, fee_asset, external_fill_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now_ts(),
                fill["order_id"],
                fill["contract"],
                fill["side"],
                fill["size"],
                fill["price"],
                fill.get("fee", 0.0),
                fill.get("fee_asset", ""),
                fill.get("external_fill_id", ""),
            ),
        )
        await self.db.conn.commit()
        return cursor.lastrowid

    # Positions
    async def open_position(self, pos: dict[str, Any]) -> int:
        cursor = await self.db.conn.execute(
            """
            INSERT INTO positions
            (opened_at, contract, direction, entry_price, size, margin, leverage,
             stop_price, tp1, tp2, tp3, status, mode)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now_ts(),
                pos["contract"],
                pos["direction"],
                pos["entry_price"],
                pos["size"],
                pos["margin"],
                pos["leverage"],
                pos["stop_price"],
                pos["tp1"],
                pos["tp2"],
                pos["tp3"],
                "open",
                pos.get("mode"),
            ),
        )
        await self.db.conn.commit()
        return cursor.lastrowid

    async def update_position_excursion(self, position_id: int, data: dict[str, Any]):
        await self.db.execute(
            """
            UPDATE positions
            SET mfe_pnl = ?, mae_pnl = ?, tp1_hit = ?, tp2_hit = ?, tp3_hit = ?
            WHERE id = ?
            """,
            (
                data.get("mfe_pnl"),
                data.get("mae_pnl"),
                int(bool(data.get("tp1_hit"))),
                int(bool(data.get("tp2_hit"))),
                int(bool(data.get("tp3_hit"))),
                position_id,
            ),
        )

    async def close_position(self, position_id: int, close: dict[str, Any]):
        await self.db.execute(
            """
            UPDATE positions
            SET closed_at = ?, exit_price = ?, gross_pnl = ?, fees = ?,
                funding = ?, net_pnl = ?, status = ?, close_reason = ?,
                mfe_pnl = ?, mae_pnl = ?, tp1_hit = ?, tp2_hit = ?, tp3_hit = ?
            WHERE id = ?
            """,
            (
                now_ts(),
                close["exit_price"],
                close["gross_pnl"],
                close["fees"],
                close["funding"],
                close["net_pnl"],
                "closed",
                close["reason"],
                close.get("mfe_pnl"),
                close.get("mae_pnl"),
                int(bool(close.get("tp1_hit"))),
                int(bool(close.get("tp2_hit"))),
                int(bool(close.get("tp3_hit"))),
                position_id,
            ),
        )

    async def get_open_positions(self) -> list[dict[str, Any]]:
        return await self.db.fetchall("SELECT * FROM positions WHERE status = 'open'")

    async def get_today_pnl(self) -> float:
        """Realized net_pnl of positions closed today (UTC)."""
        from datetime import datetime, timezone
        day_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        ).timestamp()
        row = await self.db.fetchone(
            "SELECT COALESCE(SUM(net_pnl),0) AS total FROM positions "
            "WHERE status='closed' AND excluded=0 AND closed_at >= ?",
            (day_start,),
        )
        return float(row["total"]) if row else 0.0

    async def get_closed_positions(self, limit: int = 100, live: bool = False) -> list[dict[str, Any]]:
        if live:
            return await self.db.fetchall(
                "SELECT * FROM positions WHERE status = 'closed' AND excluded = 0 "
                "AND opened_at >= COALESCE((SELECT MIN(timestamp) FROM orders "
                "WHERE external_id GLOB '[0-9]*'), 1e99) ORDER BY closed_at DESC LIMIT ?",
                (limit,),
            )
        return await self.db.fetchall(
            "SELECT * FROM positions WHERE status = 'closed' AND excluded = 0 ORDER BY closed_at DESC LIMIT ?",
            (limit,),
        )

    # Portfolio snapshots
    async def save_portfolio_snapshot(self, snapshot: dict[str, Any]):
        await self.db.execute(
            """
            INSERT INTO portfolio_snapshots
            (timestamp, total_capital, available_margin, open_positions,
             unrealized_pnl, realized_pnl, fees_paid, funding_paid)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now_ts(),
                snapshot["total_capital"],
                snapshot["available_margin"],
                snapshot["open_positions"],
                snapshot["unrealized_pnl"],
                snapshot["realized_pnl"],
                snapshot["fees_paid"],
                snapshot["funding_paid"],
            ),
        )

    # Cycles
    async def start_cycle(self) -> int:
        cursor = await self.db.conn.execute(
            "INSERT INTO cycles (started_at) VALUES (?)",
            (now_ts(),),
        )
        await self.db.conn.commit()
        return cursor.lastrowid

    async def end_cycle(self, cycle_id: int, data: dict[str, Any]):
        await self.db.execute(
            """
            UPDATE cycles
            SET ended_at = ?, position_1_contract = ?, position_1_pnl = ?,
                position_2_contract = ?, position_2_pnl = ?, fees_total = ?,
                funding_total = ?, net_pnl = ?, outcome = ?
            WHERE id = ?
            """,
            (
                now_ts(),
                data.get("position_1_contract", ""),
                data.get("position_1_pnl", 0.0),
                data.get("position_2_contract", ""),
                data.get("position_2_pnl", 0.0),
                data.get("fees_total", 0.0),
                data.get("funding_total", 0.0),
                data.get("net_pnl", 0.0),
                data.get("outcome", ""),
                cycle_id,
            ),
        )

    async def get_cycles(self, limit: int = 50) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT * FROM cycles ORDER BY started_at DESC LIMIT ?",
            (limit,),
        )

    # Bot events / log
    async def log_event(self, level: str, event_type: str, message: str, metadata: dict | None = None):
        await self.db.execute(
            "INSERT INTO bot_events (timestamp, level, event_type, message, metadata) VALUES (?, ?, ?, ?, ?)",
            (now_ts(), level, event_type, message, json.dumps(metadata or {}, default=_json_default)),
        )

    async def get_events(self, limit: int = 100) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT * FROM bot_events ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        )
