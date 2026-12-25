from typing import Annotated, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    Field,
    SecretStr,
    StringConstraints,
    model_validator,
)

from app.core.diet import Diet


def _clean(value: object) -> object:
    return value.strip().lower() if isinstance(value, str) else value


DietField = Annotated[Diet, BeforeValidator(_clean)]
Email = Annotated[
    str,
    BeforeValidator(_clean),
    StringConstraints(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
]
Password = Annotated[SecretStr, Field(min_length=8, max_length=128)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Address = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]
Allergens = Annotated[list[str], Field(max_length=50)]
Budget = Annotated[int, Field(gt=0)]
Latitude = Annotated[float, Field(ge=-90, le=90)]
Longitude = Annotated[float, Field(ge=-180, le=180)]


class EvalTokenRequest(BaseModel):
    diet: DietField
    allergens: Allergens = []
    city: str
    budget: Budget | None = None


class EvalTokenResponse(BaseModel):
    token: str


class _Position(BaseModel):
    """Optional exact position. Without it, ETAs are measured from the city centre."""

    lat: Latitude | None = None
    lng: Longitude | None = None

    @model_validator(mode="after")
    def _both_or_neither(self) -> Self:
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Send both lat and lng, or neither")
        return self


class SignupRequest(_Position):
    email: Email
    password: Password
    name: Name
    diet: DietField
    allergens: Allergens = []
    city: str
    address: Address
    default_budget: Budget | None = None


class LoginRequest(BaseModel):
    email: Email
    password: SecretStr = Field(max_length=128)


class ProfileUpdate(_Position):
    """Only the fields that are sent change. `default_budget: null` removes the budget."""

    name: Name | None = None
    diet: DietField | None = None
    allergens: Allergens | None = None
    city: str | None = None
    address: Address | None = None
    default_budget: Budget | None = None


class ProfileResponse(BaseModel):
    email: str | None
    name: str
    diet: str
    allergens: list[str]
    city: str
    address: str
    lat: float
    lng: float
    default_budget: int | None


class SessionResponse(BaseModel):
    token: str
    user: ProfileResponse
