"""The safety checks shared by search, cart, preview and checkout."""

from dataclasses import dataclass

from app.core.diet import Diet, diet_allows, stricter_diet
from app.core.errors import DomainError, ErrorCode
from app.db.models import Cart, Dish, Restaurant, User


@dataclass(frozen=True, slots=True)
class Limits:
    """What this user may eat right now: their profile, tightened by the chat session."""

    diet: Diet
    allergens: frozenset[str]

    @classmethod
    def for_user(
        cls, user: User, cart: Cart, extra_allergens: frozenset[str] = frozenset()
    ) -> "Limits":
        session_diet = Diet(cart.session_diet) if cart.session_diet else None
        return cls(
            diet=stricter_diet(Diet(user.diet), session_diet),
            allergens=frozenset(user.allergens)
            | frozenset(cart.session_allergens)
            | extra_allergens,
        )

    def violations(self, dish: Dish) -> list[DomainError]:
        errors = []
        if found := sorted(self.allergens.intersection(dish.allergens)):
            errors.append(
                DomainError(
                    ErrorCode.ALLERGEN_VIOLATION,
                    f"{dish.id} ({dish.name}) contains {', '.join(found)}.",
                )
            )
        if not diet_allows(self.diet, dish.veg_type, dish.jain_friendly):
            errors.append(
                DomainError(
                    ErrorCode.DIET_VIOLATION,
                    f"{dish.id} ({dish.name}) does not fit a {self.diet} diet.",
                )
            )
        return errors


def check_restaurant(user: User, restaurant: Restaurant) -> None:
    if restaurant.city != user.city:
        raise DomainError(
            ErrorCode.CITY_MISMATCH,
            f"{restaurant.id} is in {restaurant.city}, but the delivery address is in {user.city}.",
        )
    if not restaurant.is_open:
        raise DomainError(
            ErrorCode.RESTAURANT_CLOSED, f"{restaurant.id} ({restaurant.name}) is closed."
        )


def check_dish(limits: Limits, dish: Dish) -> None:
    if errors := limits.violations(dish):
        raise errors[0]


def check_budget(session_budget: int | None, payable_total: int) -> None:
    """Only a budget stated in chat blocks. The profile default is a warning."""
    if session_budget is not None and payable_total > session_budget:
        raise DomainError(
            ErrorCode.BUDGET_EXCEEDED,
            f"Total ₹{payable_total} is over the ₹{session_budget} budget the user set.",
        )
