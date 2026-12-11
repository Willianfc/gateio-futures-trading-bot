from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Gate.io API
    gate_api_key: str = Field(default="")
    gate_api_secret: str = Field(default="")

    # Telegram
    telegram_bot_token: str = Field(default="")
    telegram_chat_id: str = Field(default="")

    # Trading mode
    live_trading: bool = Field(default=False)

    # Capital and sizing
    total_capital_usd: float = Field(default=20.0, ge=1.0)
    max_positions: int = Field(default=2, ge=1, le=5)
    margin_per_position_usd: float = Field(default=10.0, ge=1.0)
    default_leverage: int = Field(default=10, ge=1, le=125)
    max_leverage: int = Field(default=10, ge=1, le=125)

    # Risk limits
    max_position_loss_usd: float = Field(default=2.50, ge=0.1)
    max_portfolio_loss_usd: float = Field(default=5.00, ge=0.1)
    portfolio_take_profit_usd: float = Field(default=2.00, ge=0.1)
    # Minimum TP1 distance in % of entry — must cover round-trip taker
    # fees (0.10%) with margin, otherwise every TP exits at a net loss.
    min_take_profit_pct: float = Field(default=0.20, ge=0.0)

    # Scoring
    min_entry_score: float = Field(default=80.0, ge=0.0, le=100.0)
    btc_reference_only: bool = Field(default=True)

    # Symbol whitelist — comma separated. Empty = all tradeable contracts.
    # Use this when the Gate.io API key is restricted to specific pairs.
    symbol_whitelist: str = Field(default="")

    # Exclude non-crypto TradFi perpetuals (stocks, metals, commodities)
    crypto_only: bool = Field(default=True)

    @property
    def symbol_whitelist_list(self) -> list[str]:
        if not self.symbol_whitelist.strip():
            return []
        return [s.strip().upper() for s in self.symbol_whitelist.split(",") if s.strip()]

    # Liquidity filters
    min_24h_volume_usd: float = Field(default=5_000_000.0, ge=0.0)
    max_spread_pct: float = Field(default=0.05, ge=0.0)
    min_book_depth_usd: float = Field(default=50_000.0, ge=0.0)
    max_expected_slippage_pct: float = Field(default=0.10, ge=0.0)
    min_contract_age_hours: float = Field(default=168.0, ge=0.0)

    # Volatility filters
    min_atr_pct: float = Field(default=0.03, ge=0.0)
    max_atr_pct: float = Field(default=8.0, ge=0.0)

    # Position duration
    max_position_duration_minutes: float = Field(default=120.0, ge=1.0)

    # Cooldowns
    profit_cooldown_seconds: float = Field(default=30.0, ge=0.0)
    loss_cooldown_seconds: float = Field(default=120.0, ge=0.0)

    # Entry kill switch — halts NEW entries only; open positions keep
    # their stop/trailing management. 0 disables each check.
    kill_switch_min_available_usd: float = Field(default=0.0, ge=0.0)
    max_consecutive_losses: int = Field(default=0, ge=0)

    # Database
    database_url: str = Field(default="sqlite:///data/trading.db")

    # Logging
    log_level: str = Field(default="INFO")

    # API / Frontend
    api_host: str = Field(default="0.0.0.0")
    api_port: int = Field(default=8000)
    frontend_port: int = Field(default=5173)

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        return v.upper() if v.upper() in allowed else "INFO"

    @model_validator(mode="after")
    def validate_live_mode(self):
        if self.live_trading:
            if not self.gate_api_key or not self.gate_api_secret:
                raise ValueError("LIVE_TRADING=true requires GATE_API_KEY and GATE_API_SECRET")
        if self.max_position_loss_usd > self.margin_per_position_usd:
            raise ValueError("MAX_POSITION_LOSS_USD must be <= MARGIN_PER_POSITION_USD")
        if self.max_portfolio_loss_usd > self.total_capital_usd:
            raise ValueError("MAX_PORTFOLIO_LOSS_USD must be <= TOTAL_CAPITAL_USD")
        return self

    @property
    def db_path(self) -> str:
        if self.database_url.startswith("sqlite:///"):
            return self.database_url.replace("sqlite:///", "")
        return self.database_url
