import aiosqlite

from config import Settings


class Database:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._conn: aiosqlite.Connection | None = None

    async def connect(self):
        path = self.settings.db_path
        self._conn = await aiosqlite.connect(path)
        self._conn.row_factory = aiosqlite.Row
        await self._create_tables()
        await self._migrate()

    async def _migrate(self):
        """Idempotent schema upgrades for existing databases."""
        for ddl in (
            "ALTER TABLE positions ADD COLUMN excluded INTEGER DEFAULT 0",
            "ALTER TABLE positions ADD COLUMN mode TEXT",
            "ALTER TABLE positions ADD COLUMN mfe_pnl REAL",
            "ALTER TABLE positions ADD COLUMN mae_pnl REAL",
            "ALTER TABLE positions ADD COLUMN tp1_hit INTEGER DEFAULT 0",
            "ALTER TABLE positions ADD COLUMN tp2_hit INTEGER DEFAULT 0",
            "ALTER TABLE positions ADD COLUMN tp3_hit INTEGER DEFAULT 0",
        ):
            try:
                await self.conn.execute(ddl)
            except aiosqlite.OperationalError:
                pass  # column already exists
        await self.conn.commit()

    async def close(self):
        if self._conn:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database not connected")
        return self._conn

    async def _create_tables(self):
        await self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS contracts (
                name TEXT PRIMARY KEY,
                underlying TEXT,
                quanto_multiplier REAL,
                order_size_min INTEGER,
                order_size_max INTEGER,
                order_size_step INTEGER,
                mark_type TEXT,
                leverage_min TEXT,
                leverage_max TEXT,
                funding_rate REAL,
                volume_24h_usd REAL,
                is_delisting INTEGER,
                is_reference_only INTEGER,
                created_at TEXT,
                last_updated TEXT
            );

            CREATE TABLE IF NOT EXISTS candles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                contract TEXT,
                interval TEXT,
                timestamp INTEGER,
                open REAL,
                high REAL,
                low REAL,
                close REAL,
                volume REAL,
                quote_volume REAL,
                UNIQUE(contract, interval, timestamp)
            );

            CREATE INDEX IF NOT EXISTS idx_candles_lookup
                ON candles(contract, interval, timestamp);

            CREATE TABLE IF NOT EXISTS market_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL,
                contract TEXT,
                mark_price REAL,
                last_price REAL,
                bid REAL,
                ask REAL,
                spread_pct REAL,
                obi REAL,
                bid_depth_01 REAL,
                ask_depth_01 REAL,
                volume_24h REAL,
                funding_rate REAL,
                open_interest REAL,
                long_score REAL,
                short_score REAL
            );

            CREATE INDEX IF NOT EXISTS idx_snapshots_contract_time
                ON market_snapshots(contract, timestamp);

            CREATE TABLE IF NOT EXISTS signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL,
                contract TEXT,
                direction TEXT,
                score REAL,
                entry_price REAL,
                stop_price REAL,
                tp1 REAL,
                tp2 REAL,
                tp3 REAL,
                margin REAL,
                leverage INTEGER,
                size INTEGER,
                expected_risk REAL,
                expected_rr REAL,
                btc_regime TEXT,
                metadata TEXT,
                status TEXT DEFAULT 'pending'
            );

            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL,
                signal_id INTEGER,
                contract TEXT,
                side TEXT,
                size INTEGER,
                price REAL,
                order_type TEXT,
                external_id TEXT,
                status TEXT,
                error TEXT
            );

            CREATE TABLE IF NOT EXISTS fills (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL,
                order_id INTEGER,
                contract TEXT,
                side TEXT,
                size INTEGER,
                price REAL,
                fee REAL,
                fee_asset TEXT,
                external_fill_id TEXT
            );

            CREATE TABLE IF NOT EXISTS positions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                opened_at REAL,
                closed_at REAL,
                contract TEXT,
                direction TEXT,
                entry_price REAL,
                exit_price REAL,
                size INTEGER,
                margin REAL,
                leverage INTEGER,
                stop_price REAL,
                tp1 REAL,
                tp2 REAL,
                tp3 REAL,
                gross_pnl REAL,
                fees REAL,
                funding REAL,
                net_pnl REAL,
                status TEXT DEFAULT 'open',
                close_reason TEXT,
                excluded INTEGER DEFAULT 0
            );

            CREATE INDEX IF NOT EXISTS idx_positions_status
                ON positions(status);

            CREATE TABLE IF NOT EXISTS portfolio_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL,
                total_capital REAL,
                available_margin REAL,
                open_positions INTEGER,
                unrealized_pnl REAL,
                realized_pnl REAL,
                fees_paid REAL,
                funding_paid REAL
            );

            CREATE TABLE IF NOT EXISTS cycles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at REAL,
                ended_at REAL,
                position_1_contract TEXT,
                position_1_pnl REAL,
                position_2_contract TEXT,
                position_2_pnl REAL,
                fees_total REAL,
                funding_total REAL,
                net_pnl REAL,
                outcome TEXT
            );

            CREATE TABLE IF NOT EXISTS bot_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL,
                level TEXT,
                event_type TEXT,
                message TEXT,
                metadata TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_bot_events_time
                ON bot_events(timestamp);
            """
        )
        await self.conn.commit()

    async def execute(self, sql: str, params: tuple = ()):
        await self.conn.execute(sql, params)
        await self.conn.commit()

    async def fetchone(self, sql: str, params: tuple = ()):
        async with self.conn.execute(sql, params) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def fetchall(self, sql: str, params: tuple = ()):
        async with self.conn.execute(sql, params) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]
