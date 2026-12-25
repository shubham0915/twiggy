from fastapi import APIRouter

from app.api.deps import SessionDep, SettingsDep
from app.schemas.auth import EvalTokenRequest, EvalTokenResponse
from app.services import auth_service

router = APIRouter(prefix="/api/eval", tags=["eval"])


@router.post("/token")
async def create_token(
    body: EvalTokenRequest, session: SessionDep, settings: SettingsDep
) -> EvalTokenResponse:
    """Create a fresh user with this profile and return their MCP bearer token."""
    token = await auth_service.create_eval_user(session, body, settings.eval_token_ttl_hours)
    return EvalTokenResponse(token=token)
