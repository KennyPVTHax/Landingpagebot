"""Read-only identity validation for the dashboard preview. No publishing APIs."""
import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

def verify_identity(raw: str, bot_token: str, *, now: int | None = None) -> int:
    """Return a verified Telegram user ID, or raise ValueError."""
    if not bot_token or not raw or len(raw) > 16384:
        raise ValueError("Invalid identity")
    try:
        pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=True,
                          max_num_fields=64, encoding="utf-8", errors="strict")
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError("Duplicate field")
        supplied = data.pop("hash")
        if len(supplied) != 64 or any(c not in "0123456789abcdef" for c in supplied):
            raise ValueError("Invalid signature")
        message = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
        key = hmac.digest(b"WebAppData", bot_token.encode(), "sha256")
        expected = hmac.new(key, message.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, supplied):
            raise ValueError("Invalid signature")
        timestamp = int(data["auth_date"])
        clock = int(time.time()) if now is None else now
        if not -30 <= clock - timestamp <= 300:
            raise ValueError("Expired identity")
        user = json.loads(data["user"])
        user_id = user["id"]
        if type(user_id) is not int or not 0 < user_id < 2**52:
            raise ValueError("Invalid identity")
        return user_id
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Invalid or expired Telegram identity") from exc
