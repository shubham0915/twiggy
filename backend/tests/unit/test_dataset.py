"""Facts the rules rely on. A failure means the dataset changed."""

import json

import pytest

from app.config import REPO_ROOT
from app.core.city import CITY_CENTRES
from app.core.diet import ALLERGENS

DATA = REPO_ROOT / "data" / "twiggy_genie_v1"
RESTAURANTS = json.loads((DATA / "restaurants.json").read_text())
DISHES = json.loads((DATA / "dishes.json").read_text())


def test_ids_are_complete():
    assert [r["id"] for r in RESTAURANTS] == [f"R{i:03}" for i in range(1, 121)]
    assert [d["id"] for d in DISHES] == [f"D{i:04}" for i in range(1, 3001)]


def test_allergen_vocabulary_matches():
    assert {a for d in DISHES for a in d["allergens"]} == ALLERGENS


def test_city_centres_match_the_restaurants():
    assert {r["city"] for r in RESTAURANTS} == set(CITY_CENTRES)
    for city, (lat, lng) in CITY_CENTRES.items():
        rows = [r for r in RESTAURANTS if r["city"] == city]
        assert lat == pytest.approx(sum(r["lat"] for r in rows) / len(rows), abs=1e-4)
        assert lng == pytest.approx(sum(r["lng"] for r in rows) / len(rows), abs=1e-4)
