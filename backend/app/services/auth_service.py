"""Accounts, profiles and opaque bearer tokens. Only a token's SHA-256 hash is stored."""

import asyncio
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.city import normalize_city, resolve_location
from app.core.diet import normalize_allergens
from app.core.errors import DomainError, ErrorCode
from app.core.passwords import hash_password, verify_password
from app.core.throttle import FailureThrottle
from app.db.models import AuthToken, Cart, User
from app.schemas.auth import (
    EvalTokenRequest,
    LoginRequest,
    ProfileResponse,
    ProfileUpdate,
    SignupRequest,
)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _issue_token(session: AsyncSession, user: User, label: str, ttl_hours: int) -> str:
    token = f"twg_{secrets.token_urlsafe(32)}"
    session.add(
        AuthToken(
            user_id=user.id,
            token_hash=_hash(token),
            label=label,
            expires_at=datetime.now(UTC) + timedelta(hours=ttl_hours),
        )
    )
    return token


async def _create_user(session: AsyncSession, user: User) -> None:
    session.add(user)
    await session.flush()
    session.add(Cart(user_id=user.id))


async def create_eval_user(session: AsyncSession, request: EvalTokenRequest, ttl_hours: int) -> str:
    """Create a fresh user at the city centre and return their bearer token."""
    allergens = normalize_allergens(request.allergens)
    city = normalize_city(request.city)
    lat, lng = resolve_location(city, None, None)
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
    await _create_user(session, user)
    token = _issue_token(session, user, "eval", ttl_hours)
    await session.commit()
    return token


async def signup(session: AsyncSession, request: SignupRequest, ttl_hours: int) -> tuple[str, User]:
    allergens = normalize_allergens(request.allergens)
    city = normalize_city(request.city)
    lat, lng = resolve_location(city, request.lat, request.lng)
    # Hashing is slow on purpose, so keep it off the event loop.
    password_hash = await asyncio.to_thread(hash_password, request.password.get_secret_value())
    user = User(
        email=request.email,
        password_hash=password_hash,
        name=request.name,
        diet=request.diet.value,
        allergens=sorted(allergens),
        city=city,
        address_text=request.address,
        lat=lat,
        lng=lng,
        default_budget=request.default_budget,
    )
    try:
        await _create_user(session, user)
    except IntegrityError as error:
        raise DomainError(
            ErrorCode.EMAIL_TAKEN, "An account with this email already exists."
        ) from error
    token = _issue_token(session, user, "web", ttl_hours)
    await session.commit()
    return token, user


async def login(
    session: AsyncSession, request: LoginRequest, ttl_hours: int, throttle: FailureThrottle
) -> tuple[str, User]:
    if throttle.is_blocked(request.email):
        raise DomainError(ErrorCode.TOO_MANY_ATTEMPTS, "Too many attempts. Try again in a minute.")
    user = await session.scalar(select(User).where(User.email == request.email))
    valid = await asyncio.to_thread(
        verify_password,
        request.password.get_secret_value(),
        user.password_hash if user else None,
    )
    if user is None or not valid:
        throttle.record_failure(request.email)
        raise DomainError(ErrorCode.INVALID_CREDENTIALS, "Wrong email or password.")
    throttle.reset(request.email)
    token = _issue_token(session, user, "web", ttl_hours)
    await session.commit()
    return token, user


async def revoke_token(session: AsyncSession, token: str) -> None:
    await session.execute(
        update(AuthToken)
        .where(AuthToken.token_hash == _hash(token))
        .values(revoked_at=datetime.now(UTC))
    )
    await session.commit()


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


async def update_profile(session: AsyncSession, user_id: UUID, changes: ProfileUpdate) -> User:
    user = await get_user(session, user_id)
    if changes.name is not None:
        user.name = changes.name
    if changes.diet is not None:
        user.diet = changes.diet.value
    if changes.allergens is not None:
        user.allergens = sorted(normalize_allergens(changes.allergens))
    if "default_budget" in changes.model_fields_set:
        user.default_budget = changes.default_budget

    city = normalize_city(changes.city) if changes.city is not None else user.city
    moved = city != user.city
    if moved or changes.address is not None or changes.lat is not None:
        # An old street or position means nothing at a new address.
        user.lat, user.lng = resolve_location(city, changes.lat, changes.lng)
        user.address_text = changes.address or (
            f"City centre, {city}" if moved else user.address_text
        )
        user.city = city
    await session.commit()
    return user


def profile_response(user: User) -> ProfileResponse:
    return ProfileResponse(
        email=user.email,
        name=user.name,
        diet=user.diet,
        allergens=user.allergens,
        city=user.city,
        address=user.address_text,
        lat=user.lat,
        lng=user.lng,
        default_budget=user.default_budget,
    )
