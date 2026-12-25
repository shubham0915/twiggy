import pytest

from app.core.city import CITY_CENTRES, resolve_location
from app.core.errors import DomainError
from app.core.passwords import hash_password, verify_password
from app.core.throttle import FailureThrottle


def test_password_hashing():
    stored = hash_password("correct horse")
    assert stored.startswith("$argon2id$")
    assert verify_password("correct horse", stored)
    assert not verify_password("wrong", stored)
    assert not verify_password("no account has this password", None)


def test_throttle_blocks_then_recovers():
    now = [0.0]
    throttle = FailureThrottle(limit=2, window_seconds=60, clock=lambda: now[0])
    throttle.record_failure("a")
    assert not throttle.is_blocked("a")
    throttle.record_failure("a")
    assert throttle.is_blocked("a")
    assert not throttle.is_blocked("b")
    now[0] = 60
    assert not throttle.is_blocked("a")


def test_position_must_be_in_the_city():
    assert resolve_location("Pune", None, None) == CITY_CENTRES["Pune"]
    assert resolve_location("Pune", 18.52, 73.85) == (18.52, 73.85)
    with pytest.raises(DomainError):
        resolve_location("Pune", *CITY_CENTRES["Delhi"])
