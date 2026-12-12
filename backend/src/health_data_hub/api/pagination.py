from __future__ import annotations

import base64
import binascii
import json


def encode_record_cursor(record_id: int) -> str:
    payload = json.dumps(record_id).encode()
    return base64.urlsafe_b64encode(payload).decode().rstrip("=")


def decode_record_cursor(cursor: str) -> int:
    try:
        padding = "=" * (-len(cursor) % 4)
        decoded = base64.b64decode(cursor + padding, altchars=b"-_", validate=True)
        payload = json.loads(decoded)
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("Invalid pagination cursor") from error
    if isinstance(payload, bool) or not isinstance(payload, int) or payload <= 0:
        raise ValueError("Invalid pagination cursor")
    return payload


def encode_workout_cursor(start_ts: int | None, workout_id: int) -> str:
    payload = json.dumps([1, start_ts, workout_id]).encode()
    return base64.urlsafe_b64encode(payload).decode().rstrip("=")


def decode_workout_cursor(cursor: str) -> tuple[int | None, int]:
    try:
        padding = "=" * (-len(cursor) % 4)
        payload = json.loads(base64.b64decode(cursor + padding, altchars=b"-_", validate=True))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("Invalid workout pagination cursor") from error
    if (
        not isinstance(payload, list)
        or len(payload) != 3
        or type(payload[0]) is not int
        or payload[0] != 1
        or type(payload[2]) is not int
        or not 0 < payload[2] < 2**63
        or (
            payload[1] is not None
            and (type(payload[1]) is not int or not -(2**63) <= payload[1] < 2**63)
        )
    ):
        raise ValueError("Invalid workout pagination cursor")
    return payload[1], payload[2]


__all__ = [
    "decode_record_cursor",
    "decode_workout_cursor",
    "encode_record_cursor",
    "encode_workout_cursor",
]
