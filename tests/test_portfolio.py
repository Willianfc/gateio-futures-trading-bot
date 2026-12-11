import pytest

from config import Settings
from risk.portfolio import PortfolioRisk, PositionSnapshot


@pytest.fixture
def settings():
    # Fixed test thresholds — independent of the real .env values
    return Settings(
        _env_file=None,
        live_trading=False,
        gate_api_key="",
        gate_api_secret="",
        telegram_bot_token="",
        telegram_chat_id="",
        total_capital_usd=20,
        margin_per_position_usd=10,
        max_position_loss_usd=2.50,
        max_portfolio_loss_usd=5.00,
        portfolio_take_profit_usd=2.00,
    )


def test_portfolio_take_profit(settings):
    portfolio = PortfolioRisk(settings=settings)
    portfolio.add_position(PositionSnapshot(
        symbol="ETH_USDT",
        direction="LONG",
        size=10,
        entry_price=100,
        current_price=120,
        margin=10,
        leverage=10,
        unrealized_pnl=2.0,
    ))
    portfolio.add_position(PositionSnapshot(
        symbol="SOL_USDT",
        direction="LONG",
        size=10,
        entry_price=50,
        current_price=50,
        margin=10,
        leverage=10,
        unrealized_pnl=0.0,
    ))
    assert portfolio.check_portfolio_tp()


def test_portfolio_stop_loss(settings):
    portfolio = PortfolioRisk(settings=settings)
    portfolio.add_position(PositionSnapshot(
        symbol="ETH_USDT",
        direction="LONG",
        size=10,
        entry_price=100,
        current_price=90,
        margin=10,
        leverage=10,
        unrealized_pnl=-3.0,
    ))
    portfolio.add_position(PositionSnapshot(
        symbol="SOL_USDT",
        direction="SHORT",
        size=10,
        entry_price=50,
        current_price=55,
        margin=10,
        leverage=10,
        unrealized_pnl=-3.0,
    ))
    assert portfolio.check_global_stop()


def test_individual_stop(settings):
    portfolio = PortfolioRisk(settings=settings)
    pos = PositionSnapshot(
        symbol="ETH_USDT",
        direction="LONG",
        size=10,
        entry_price=100,
        current_price=80,
        margin=10,
        leverage=10,
        unrealized_pnl=-2.5,
    )
    portfolio.add_position(pos)
    assert portfolio.individual_stop_hit(pos)


def test_net_pnl_calculation(settings):
    portfolio = PortfolioRisk(settings=settings)
    portfolio.fees_total = 0.10
    portfolio.funding_total = 0.05
    portfolio.add_position(PositionSnapshot(
        symbol="ETH_USDT",
        direction="LONG",
        size=10,
        entry_price=100,
        current_price=110,
        margin=10,
        leverage=10,
        unrealized_pnl=1.0,
    ))
    assert portfolio.net_pnl() == pytest.approx(0.85)


@pytest.mark.asyncio
async def test_live_broker_does_not_adopt_unverified_exchange_positions(settings):
    from execution.gate_live import GateLiveBroker

    class Client:
        async def get_positions(self):
            return [{"contract": "BTC_USDT", "size": -3, "entry_price": "82387.3", "mark_price": "82343.09", "margin": "2.9876", "leverage": "10", "unrealised_pnl": "0.013"}]

        async def get_account(self):
            return {"available": "13.17701", "total": "2.9876", "unrealised_pnl": "0.013"}

    broker = GateLiveBroker(settings, Client(), {})
    await broker.recover_positions([])
    snapshot = await broker.exchange_snapshot()
    assert await broker.get_open_positions() == []
    assert snapshot["account"]["available"] == "13.17701"
    assert snapshot["positions"][0]["contract"] == "BTC_USDT"
    assert broker.reconciliation_issues(snapshot, []) == []


@pytest.mark.asyncio
async def test_live_broker_detects_stale_local_position_without_closing_it(settings):
    from execution.gate_live import GateLiveBroker

    class Client:
        async def get_positions(self):
            return []

        async def get_account(self):
            return {"available": "13.17"}

    broker = GateLiveBroker(settings, Client(), {})
    position = {"contract": "DOGE_USDT", "size": 113, "direction": "SHORT", "status": "open"}
    broker.positions.append(position)
    snapshot = await broker.exchange_snapshot()
    assert "DOGE_USDT" in broker.reconciliation_issues(snapshot, [])
    assert position["status"] == "open"


@pytest.mark.asyncio
async def test_dashboard_live_uses_only_gate_balance_and_positions(monkeypatch):
    from types import SimpleNamespace
    from api.server import APP_STATE, build_dashboard_message
    from execution.gate_live import GateLiveBroker

    class Client:
        async def get_positions(self):
            return [{"contract": "BTC_USDT", "size": -3, "entry_price": "82387.3", "mark_price": "82343.09", "margin": "2.9876", "leverage": "10", "unrealised_pnl": "0.013"}]

        async def get_account(self):
            return {"available": "13.17701", "total": "2.9876", "unrealised_pnl": "0.013"}

    class Repo:
        async def get_open_positions(self):
            return [{"contract": "DOGE_USDT", "status": "open", "excluded": 0}]

        async def get_closed_positions(self, **kwargs):
            assert kwargs["live"] is True
            return []

    class Metrics:
        async def calculate(self):
            return {"net_pnl": 41.9076}

    settings = SimpleNamespace(live_trading=True, total_capital_usd=20, min_entry_score=55)
    broker = GateLiveBroker(settings, Client(), {})
    portfolio = SimpleNamespace(risk=SimpleNamespace(to_dict=lambda: {
        "positions": [{"symbol": "DOGE_USDT", "margin": 9.94}], "net_pnl": 1.15}))
    monkeypatch.setitem(APP_STATE, "settings", settings)
    monkeypatch.setitem(APP_STATE, "market", None)
    monkeypatch.setitem(APP_STATE, "selector", None)
    monkeypatch.setitem(APP_STATE, "portfolio", portfolio)
    monkeypatch.setitem(APP_STATE, "metrics", Metrics())
    monkeypatch.setitem(APP_STATE, "health", None)
    monkeypatch.setitem(APP_STATE, "broker", broker)
    monkeypatch.setitem(APP_STATE, "repo", Repo())
    message = await build_dashboard_message()
    assert message["equity"]["current"] == 13.17701
    assert message["equity"]["realized"] is None
    assert message["portfolio"]["positions"] == []
    assert [p["symbol"] for p in message["portfolio"]["external_positions"]] == ["BTC_USDT"]
    assert message["equity"]["unrealized"] == 0
    assert message["equity"]["external_unrealized"] == 0.013
    assert message["reconciliation_issues"] == ["DOGE_USDT"]


@pytest.mark.asyncio
async def test_dashboard_live_does_not_show_local_balance_when_gate_unavailable(monkeypatch):
    from types import SimpleNamespace
    from api.server import APP_STATE, build_dashboard_message
    from execution.gate_live import GateLiveBroker

    class Client:
        async def get_positions(self):
            raise RuntimeError("Gate unavailable")

    settings = SimpleNamespace(live_trading=True, total_capital_usd=20, min_entry_score=55)
    monkeypatch.setitem(APP_STATE, "settings", settings)
    monkeypatch.setitem(APP_STATE, "market", None)
    monkeypatch.setitem(APP_STATE, "selector", None)
    monkeypatch.setitem(APP_STATE, "portfolio", SimpleNamespace(risk=SimpleNamespace(
        to_dict=lambda: {"positions": [{"symbol": "DOGE_USDT"}], "net_pnl": 1.15})))
    monkeypatch.setitem(APP_STATE, "health", None)
    monkeypatch.setitem(APP_STATE, "repo", None)
    monkeypatch.setitem(APP_STATE, "broker", GateLiveBroker(settings, Client(), {}))
    async def metrics():
        return {"net_pnl": 41.9076}
    monkeypatch.setitem(APP_STATE, "metrics", SimpleNamespace(calculate=metrics))
    message = await build_dashboard_message()
    assert message["equity"]["current"] is None
    assert message["portfolio"]["positions"] == []
    assert message["reconciliation_issues"] == ["Gate data unavailable"]


@pytest.mark.asyncio
async def test_live_broker_never_sends_btc_orders(settings):
    from types import SimpleNamespace
    from execution.gate_live import GateLiveBroker

    class Client:
        async def set_leverage(self, *args):
            raise AssertionError("BTC leverage must not be changed")

        async def create_order(self, *args):
            raise AssertionError("BTC order must not be sent")

    broker = GateLiveBroker(settings, Client(), {})
    with pytest.raises(ValueError, match="BTC_USDT"):
        await broker.open_position(SimpleNamespace(contract="BTC_USDT"))
    with pytest.raises(ValueError, match="BTC_USDT"):
        await broker.close_position({"contract": "BTC_USDT", "status": "open"}, "stop_loss")
    broker.positions.append({"contract": "BTC_USDT", "status": "open"})
    assert await broker.get_open_positions() == []
