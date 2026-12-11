import pytest

from config import Settings
from exchange.contracts import PerpContract
from risk.position_size import calculate_position_size, validate_position_size


@pytest.fixture
def contract_btc_like():
    return PerpContract(
        name="BTC_USDT",
        underlying="BTC",
        quanto_multiplier=0.0001,
        order_size_min=1,
        order_size_max=1_000_000,
        order_size_step=1,
        mark_type="index",
        leverage_min="1",
        leverage_max="125",
        funding_rate=0.0001,
    )


@pytest.fixture
def settings():
    return Settings()


def test_quantity_calculation(contract_btc_like, settings):
    margin = settings.margin_per_position_usd
    leverage = settings.default_leverage
    price = 100_000.0
    stop = 99_000.0
    size, actual_margin, risk = calculate_position_size(
        margin, leverage, contract_btc_like, price, stop, "LONG"
    )
    expected_notional = margin * leverage
    expected_size = int(expected_notional / (price * contract_btc_like.quanto_multiplier))
    assert size == expected_size
    assert actual_margin > 0
    assert risk > 0


def test_quantity_respects_step_and_min(contract_btc_like, settings):
    contract_btc_like.order_size_step = 10
    contract_btc_like.order_size_min = 5
    size, _, _ = calculate_position_size(
        settings.margin_per_position_usd,
        settings.default_leverage,
        contract_btc_like,
        100_000.0,
        99_000.0,
        "LONG",
    )
    assert size % contract_btc_like.order_size_step == 0
    assert size >= contract_btc_like.order_size_min


def test_validate_position_size(contract_btc_like, settings):
    size, margin, risk = calculate_position_size(
        settings.margin_per_position_usd,
        settings.default_leverage,
        contract_btc_like,
        100_000.0,
        99_000.0,
        "LONG",
    )
    ok, msg = validate_position_size(size, margin, risk, contract_btc_like, settings)
    assert ok, msg


def test_validate_position_size_rejects_excessive_margin(contract_btc_like, settings):
    ok, msg = validate_position_size(999_999, 9999.0, 0.1, contract_btc_like, settings)
    assert not ok
    assert "margin" in msg.lower()
