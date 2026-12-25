"""Append-only record of allowed and blocked actions."""

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditLog


def record(
    session: AsyncSession,
    *,
    user_id: UUID,
    source: str,
    action: str,
    reason_code: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditLog(
            user_id=user_id,
            source=source,
            action=action,
            outcome="blocked" if reason_code else "allow",
            reason_code=reason_code,
            details=details or {},
        )
    )
