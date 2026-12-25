"""Users and opaque bearer tokens. Only a token's SHA-256 hash is stored."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.city import CITY_CENTRES, normalize_city
from app.core.diet import normalize_allergens
from app.db.models import AuthToken, Cart, User
from app.schemas.auth import EvalTokenRequest


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create_eval_user(session: AsyncSession, request: EvalTokenRequest, ttl_hours: int) -> str:
    """Create a fresh user at the city centre and return their bearer token."""
    allergens = normalize_allergens(request.allergens)
    city = normalize_city(request.city)
    lat, lng = CITY_CENTRES[city]
    user = User(
        name="Eval user",
        diet=request.diet.value,
        allergens=sorted(allergens),
        city=city,
        address_text=f"City centre, {city}",
        lat=lat,
        lng=lng,
        default_budget=request.budget,
        is_eval_user=True,
    )
    session.add(user)
    await session.flush()

    token = f"twg_{secrets.token_urlsafe(32)}"
    session.add(Cart(user_id=user.id))
    session.add(
        AuthToken(
            user_id=user.id,
            token_hash=_hash(token),
            label="eval",
            expires_at=datetime.now(UTC) + timedelta(hours=ttl_hours),
        )
    )
    await session.commit()
    return token


async def find_token(session: AsyncSession, token: str) -> AuthToken | None:
    """Return the token row if it is known, unexpired and not revoked."""
    return await session.scalar(
        select(AuthToken).where(
            AuthToken.token_hash == _hash(token),
            AuthToken.expires_at > datetime.now(UTC),
            AuthToken.revoked_at.is_(None),
        )
    )


async def get_user(session: AsyncSession, user_id: UUID) -> User:
    return await session.get_one(User, user_id)
