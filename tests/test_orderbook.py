from market.orderbook import OrderBook


def test_order_book_snapshot_and_update():
    ob = OrderBook("ETH_USDT")
    snapshot = {
        "id": 100,
        "bids": [{"p": "2000.00", "s": "10"}, {"p": "1999.00", "s": "5"}],
        "asks": [{"p": "2001.00", "s": "8"}, {"p": "2002.00", "s": "4"}],
    }
    assert ob.snapshot(snapshot)
    assert ob.best_bid() == 2000.0
    assert ob.best_ask() == 2001.0
    assert ob.mid_price() == 2000.5

    # Valid continuation update
    update = {"U": 101, "u": 102, "b": [{"p": "2000.00", "s": "0"}], "a": [{"p": "2001.00", "s": "6"}]}
    assert ob.apply_update(update)
    assert 2000.0 not in ob.bids
    assert ob.asks[2001.0] == 6.0


def test_order_book_gap_detection():
    ob = OrderBook("ETH_USDT")
    ob.snapshot({"id": 100, "bids": [{"p": "2000", "s": "10"}], "asks": [{"p": "2001", "s": "10"}]})
    update = {"U": 105, "u": 106, "b": [], "a": []}  # gap
    assert not ob.apply_update(update)
    assert not ob.synced
