from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field

from app.core.diet import Diet


def _clean_diet(value: object) -> object:
    return value.strip().lower() if isinstance(value, str) else value


class EvalTokenRequest(BaseModel):
    diet: Annotated[Diet, BeforeValidator(_clean_diet)]
    allergens: list[str] = Field(default_factory=list, max_length=50)
    city: str
    budget: int | None = Field(default=None, gt=0)


class EvalTokenResponse(BaseModel):
    token: str
