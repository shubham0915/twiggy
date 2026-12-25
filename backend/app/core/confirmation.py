"""Confirmation ids and the fingerprint that ties one to an exact cart."""

import hashlib
import json
import secrets
from collections.abc import Iterable

HIGH_VALUE_THRESHOLD = 2000


def new_confirmation_id() -> str:
    return f"cfm_{secrets.token_urlsafe(16)}"


def needs_high_value_ack(payable_total: int) -> bool:
    return payable_total > HIGH_VALUE_THRESHOLD


def cart_fingerprint(
    *, lines: Iterable[tuple[str, int, int]], address: str, payable_total: int
) -> str:
    """`lines` is (dish id, quantity, unit price); their order does not matter."""
    payload = json.dumps(
        {"lines": sorted(lines), "address": address, "total": payable_total},
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode()).hexdigest()
