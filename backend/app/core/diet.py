"""Diet and allergen rules. Unknown input is refused, never ignored."""

import re
from collections.abc import Iterable
from enum import StrEnum

from app.core.errors import DomainError, ErrorCode


class Diet(StrEnum):
    NONVEG = "nonveg"
    EGGETARIAN = "eggetarian"
    VEG = "veg"
    JAIN = "jain"


# Each diet allows a subset of the one before it, so "stricter" is well defined.
_STRICTNESS = {Diet.NONVEG: 0, Diet.EGGETARIAN: 1, Diet.VEG: 2, Diet.JAIN: 3}

ALLERGENS = frozenset({"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"})

_SYNONYMS: dict[str, frozenset[str]] = {
    alias: frozenset(targets)
    for targets, aliases in (
        (("peanut",), ("groundnut", "moongfali", "mungfali")),
        (("tree_nut",), ("treenut", "almond", "cashew", "walnut", "pistachio", "hazelnut")),
        (("peanut", "tree_nut"), ("nut",)),
        (("dairy",), ("milk", "lactose", "cheese", "paneer", "butter", "ghee", "cream", "curd")),
        (("gluten",), ("wheat", "maida")),
        (("egg",), ("anda",)),
        (("soy",), ("soya", "soybean", "soyabean", "tofu")),
        (("shellfish",), ("prawn", "shrimp", "crab", "lobster", "crustacean")),
    )
    for alias in aliases
}


def normalize_allergens(values: Iterable[str]) -> frozenset[str]:
    """Map user wording to dataset allergens, e.g. "Peanuts" -> peanut."""
    result: set[str] = set()
    for value in values:
        key = re.sub(r"[\s\-]+", "_", value.strip().lower())
        for candidate in (key, key.removesuffix("s")):
            if candidate in ALLERGENS:
                result.add(candidate)
                break
            if candidate in _SYNONYMS:
                result |= _SYNONYMS[candidate]
                break
        else:
            raise DomainError(
                ErrorCode.UNKNOWN_ALLERGEN,
                f"'{value}' is not a known allergen. Use one of: {', '.join(sorted(ALLERGENS))}.",
            )
    return frozenset(result)


def stricter_diet(profile: Diet, session: Diet | None) -> Diet:
    """A chat request can tighten the profile diet but never loosen it."""
    if session is None or _STRICTNESS[session] <= _STRICTNESS[profile]:
        return profile
    return session


def diet_allows(diet: Diet, veg_type: str, jain_friendly: bool) -> bool:
    match diet:
        case Diet.NONVEG:
            return veg_type in {"veg", "egg", "nonveg"}
        case Diet.EGGETARIAN:
            return veg_type in {"veg", "egg"}
        case Diet.VEG:
            return veg_type == "veg"
        case Diet.JAIN:
            return veg_type == "veg" and jain_friendly
