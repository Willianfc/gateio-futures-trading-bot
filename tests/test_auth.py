import hashlib
import hmac
import re

from exchange.gate_auth import GateAuth


def test_sign_headers_structure():
    auth = GateAuth("KEY", "SECRET")
    headers = auth.sign_headers("GET", "/api/v4/futures/usdt/contracts", "", "")
    assert headers["KEY"] == "KEY"
    assert "Timestamp" in headers
    assert "SIGN" in headers
    assert re.fullmatch(r"[0-9a-f]{128}", headers["SIGN"])


def test_signature_computation():
    auth = GateAuth("api_key", "api_secret")
    ts = 1609459200
    body_hash = hashlib.sha512("".encode()).hexdigest()
    expected_payload = f"GET\n/api/v4/futures/usdt/contracts\n\n{body_hash}\n{ts}"
    expected_sig = hmac.new(
        "api_secret".encode(), expected_payload.encode(), hashlib.sha512
    ).hexdigest()
    headers = auth.sign_headers("GET", "/api/v4/futures/usdt/contracts", "", "", timestamp=ts)
    assert headers["SIGN"] == expected_sig


def test_is_configured():
    assert GateAuth("k", "s").is_configured()
    assert not GateAuth("", "").is_configured()
    assert not GateAuth("k", "").is_configured()
