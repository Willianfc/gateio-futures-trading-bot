import hashlib
import hmac
import time


class GateAuth:
    def __init__(self, api_key: str, api_secret: str):
        self.api_key = api_key
        self.api_secret = api_secret

    def is_configured(self) -> bool:
        return bool(self.api_key) and bool(self.api_secret)

    def sign_headers(
        self,
        method: str,
        url_path: str,
        query_string: str = "",
        body: str = "",
        timestamp: int | None = None,
    ) -> dict[str, str]:
        if timestamp is None:
            timestamp = int(time.time())

        body_hash = hashlib.sha512(body.encode("utf-8")).hexdigest()
        payload = f"{method}\n{url_path}\n{query_string}\n{body_hash}\n{timestamp}"
        signature = hmac.new(
            self.api_secret.encode("utf-8"),
            payload.encode("utf-8"),
            hashlib.sha512,
        ).hexdigest()

        return {
            "KEY": self.api_key,
            "Timestamp": str(timestamp),
            "SIGN": signature,
            "Content-Type": "application/json",
        }

    def ws_auth_payload(self) -> dict:
        timestamp = int(time.time())
        signature = hmac.new(
            self.api_secret.encode("utf-8"),
            f"{timestamp}".encode("utf-8"),
            hashlib.sha512,
        ).hexdigest()
        return {
            "time": timestamp,
            "channel": "futures.login",
            "event": "api",
            "payload": {
                "key": self.api_key,
                "signature": signature,
                "timestamp": str(timestamp),
            },
        }
