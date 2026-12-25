"""Pure rules: no database, no network."""

import pytest

from app.core.city import normalize_city
from app.core.confirmation import cart_fingerprint, needs_high_value_ack
from app.core.diet import Diet, diet_allows, normalize_allergens, stricter_diet
from app.core.errors import DomainError, ErrorCode
from app.core.eta import eta_minutes
from app.core.pricing import FeePolicy, compute_totals
from app.db.session import asyncpg_url


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (["peanut"], {"peanut"}),
        (["Peanuts "], {"peanut"}),
        (["nuts"], {"peanut", "tree_nut"}),
        (["Tree Nuts"], {"tree_nut"}),
        (["milk", "EGGS"], {"dairy", "egg"}),
        (["moongfali"], {"peanut"}),
        (["prawns"], {"shellfish"}),
        ([], set()),
    ],
)
def test_allergen_wording_is_normalized(given, expected):
    assert normalize_allergens(given) == expected


@pytest.mark.parametrize("value", ["sesame", "", "peanutty"])
def test_unknown_allergen_is_refused(value):
    with pytest.raises(DomainError) as error:
        normalize_allergens([value])
    assert error.value.code == ErrorCode.UNKNOWN_ALLERGEN


@pytest.mark.parametrize(
    ("diet", "allowed"),
    [
        (Diet.NONVEG, {("veg", True), ("veg", False), ("egg", False), ("nonveg", False)}),
        (Diet.EGGETARIAN, {("veg", True), ("veg", False), ("egg", False)}),
        (Diet.VEG, {("veg", True), ("veg", False)}),
        (Diet.JAIN, {("veg", True)}),
    ],
)
def test_diet_rules(diet, allowed):
    kinds = {("veg", True), ("veg", False), ("egg", False), ("nonveg", False)}
    assert {kind for kind in kinds if diet_allows(diet, *kind)} == allowed


def test_session_diet_only_tightens():
    assert stricter_diet(Diet.VEG, Diet.NONVEG) == Diet.VEG
    assert stricter_diet(Diet.VEG, Diet.JAIN) == Diet.JAIN
    assert stricter_diet(Diet.VEG, None) == Diet.VEG


def test_city_aliases_and_unknown_city():
    assert normalize_city(" bangalore ") == "Bengaluru"
    with pytest.raises(DomainError):
        normalize_city("Kolkata")


def test_eta_rounds_up():
    assert eta_minutes(10, 0) == 12
    assert eta_minutes(10, 0.01) == 13


def test_totals_default_to_dish_prices():
    assert compute_totals([(343, 2)], FeePolicy()).payable_total == 686
    assert compute_totals([(100, 1)], FeePolicy(20, 10, 0.05)).payable_total == 135
    assert compute_totals([], FeePolicy(20, 10, 0.05)).payable_total == 0


def test_high_value_starts_above_2000():
    assert not needs_high_value_ack(2000)
    assert needs_high_value_ack(2001)


def test_fingerprint_ignores_order_but_not_content():
    lines = [("D1", 1, 100), ("D2", 2, 50)]
    base = cart_fingerprint(lines=lines, address="A", payable_total=200)
    assert base == cart_fingerprint(lines=lines[::-1], address="A", payable_total=200)
    assert base != cart_fingerprint(lines=lines, address="B", payable_total=200)
    assert base != cart_fingerprint(lines=[("D1", 2, 100)], address="A", payable_total=200)


def test_neon_url_is_adapted_for_asyncpg():
    url, use_tls = asyncpg_url("postgresql://u:p@h/db?sslmode=require&channel_binding=require")
    assert url.drivername == "postgresql+asyncpg"
    assert dict(url.query) == {}
    assert use_tls
