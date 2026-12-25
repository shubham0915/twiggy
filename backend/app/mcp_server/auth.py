"""Bearer auth for /mcp, backed by the same tokens as the REST API."""

from uuid import UUID

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier

from app.db.session import SessionFactory
from app.services import auth_service


class DatabaseTokenVerifier(TokenVerifier):
    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions

    async def verify_token(self, token: str) -> AccessToken | None:
        async with self._sessions() as session:
            row = await auth_service.find_token(session, token)
        if row is None:
            return None
        return AccessToken(
            token=token,
            client_id=row.label,
            scopes=[],
            expires_at=int(row.expires_at.timestamp()),
            subject=str(row.user_id),
        )


def current_user_id() -> UUID:
    """The caller's id, always from the verified token and never from tool input."""
    access = get_access_token()
    if access is None or access.subject is None:
        raise RuntimeError("Tool called without an authenticated user")
    return UUID(access.subject)
