from api.server import APP_STATE


def test_app_state_initial_keys():
    # Ensure shared app state has expected keys
    expected = {
        "settings", "market", "selector", "portfolio", "cycle",
        "health", "metrics", "telegram", "ws_clients", "status", "last_scan",
    }
    assert expected.issubset(set(APP_STATE.keys()))
