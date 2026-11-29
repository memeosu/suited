"""Validation of Telegram Mini App init data.

The Mini App receives a query string (``window.Telegram.WebApp.initData``) that Telegram signs
with a key derived from the bot token. Checking the signature is what proves the user id in it
is real. The bot token is a secret: it is only used to compute the signature and is never
logged, returned or put in an error message.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from urllib.parse import parse_qsl

MAX_AGE_S = 24 * 3600  # older init data is rejected
FUTURE_SKEW_S = 60  # tolerated clock difference


class InvalidInitData(Exception):
    """The init data is malformed, unsigned, tampered with or too old."""


@dataclass(frozen=True)
class TelegramUser:
    id: int
    name: str


def sign(data_check_string: str, bot_token: str) -> str:
    """The hash Telegram puts in init data for this bot."""
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    return hmac.new(secret, data_check_string.encode(), hashlib.sha256).hexdigest()


def validate_init_data(init_data: str, bot_token: str, *, now: float) -> TelegramUser:
    """Check ``init_data`` and return its user. ``now`` is a Unix time in seconds."""
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        raise InvalidInitData("malformed init data") from None
    fields: dict[str, str] = {}
    for key, value in pairs:
        if key in fields:
            raise InvalidInitData("malformed init data")
        fields[key] = value
    received = fields.pop("hash", None)
    if not received:
        raise InvalidInitData("init data is not signed")

    data_check_string = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    expected = sign(data_check_string, bot_token)
    if not hmac.compare_digest(expected.encode(), received.encode()):
        raise InvalidInitData("init data signature is wrong")

    try:
        auth_date = int(fields["auth_date"])
    except (KeyError, ValueError):
        raise InvalidInitData("init data has no valid auth_date") from None
    if now - auth_date > MAX_AGE_S:
        raise InvalidInitData("init data has expired")
    if auth_date - now > FUTURE_SKEW_S:
        raise InvalidInitData("init data is from the future")

    try:
        user = json.loads(fields["user"])
        user_id = user["id"]
        first_name = user.get("first_name", "")
        username = user.get("username", "")
    except (KeyError, ValueError, TypeError, AttributeError):
        raise InvalidInitData("init data has no user") from None
    if not isinstance(user_id, int) or isinstance(user_id, bool):
        raise InvalidInitData("init data has no user")
    name = _clean(first_name) or _clean(username) or "Player"
    return TelegramUser(id=user_id, name=name)


def _clean(value: object) -> str:
    return value.strip()[:24].strip() if isinstance(value, str) else ""
