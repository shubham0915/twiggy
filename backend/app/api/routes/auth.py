from fastapi import APIRouter, Request

from app.api.deps import SessionDep, SettingsDep, TokenDep, UserDep
from app.schemas.auth import (
    LoginRequest,
    ProfileResponse,
    ProfileUpdate,
    SessionResponse,
    SignupRequest,
)
from app.services import auth_service

router = APIRouter(prefix="/api", tags=["auth"])


@router.post("/auth/signup", status_code=201)
async def signup(
    body: SignupRequest, session: SessionDep, settings: SettingsDep
) -> SessionResponse:
    token, user = await auth_service.signup(session, body, settings.web_token_ttl_hours)
    return SessionResponse(token=token, user=auth_service.profile_response(user))


@router.post("/auth/login")
async def login(
    body: LoginRequest, request: Request, session: SessionDep, settings: SettingsDep
) -> SessionResponse:
    token, user = await auth_service.login(
        session, body, settings.web_token_ttl_hours, request.app.state.login_throttle
    )
    return SessionResponse(token=token, user=auth_service.profile_response(user))


@router.post("/auth/logout", status_code=204)
async def logout(token: TokenDep, _: UserDep, session: SessionDep) -> None:
    await auth_service.revoke_token(session, token)


@router.get("/profile")
async def get_profile(user: UserDep) -> ProfileResponse:
    return auth_service.profile_response(user)


@router.patch("/profile")
async def update_profile(
    body: ProfileUpdate, user: UserDep, session: SessionDep
) -> ProfileResponse:
    return auth_service.profile_response(await auth_service.update_profile(session, user.id, body))
