from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from health_data_hub.api.settings import ApiSettings

bearer_scheme = HTTPBearer(auto_error=False)


def get_settings(request: Request) -> ApiSettings:
    return request.app.state.settings


def require_bearer_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    settings: Annotated[ApiSettings, Depends(get_settings)],
) -> None:
    """Reject missing or incorrect bearer credentials without leaking token details."""

    authenticated = (
        credentials is not None
        and credentials.scheme.lower() == "bearer"
        and secrets.compare_digest(credentials.credentials, settings.bearer_token)
    )
    if not authenticated:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def require_sync_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    settings: Annotated[ApiSettings, Depends(get_settings)],
) -> None:
    """Authorize only the separately configured workout synchronization credential."""

    authenticated = (
        settings.sync_token is not None
        and credentials is not None
        and credentials.scheme.lower() == "bearer"
        and secrets.compare_digest(credentials.credentials, settings.sync_token)
    )
    if not authenticated:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing sync bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )


__all__ = ["get_settings", "require_bearer_token", "require_sync_token"]
