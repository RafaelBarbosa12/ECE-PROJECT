"""Validate Supabase access tokens and resolve the caller's user id."""

import logging
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from supabase import Client, create_client

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_bearer_scheme = HTTPBearer(auto_error=False, description="Supabase access token")


@lru_cache
def get_auth_client() -> Client:
    """Anon-key client used only to validate access tokens with Supabase Auth."""
    settings = get_settings()
    return create_client(settings.supabase_url, settings.supabase_anon_key)


def _user_id_from_auth_response(result: object) -> str | None:
    user = result.get("user") if isinstance(result, dict) else getattr(result, "user", None)
    if user is None:
        return None
    user_id = user.get("id") if isinstance(user, dict) else getattr(user, "id", None)
    if not user_id:
        return None
    return str(user_id)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user_id(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    client: Annotated[Client, Depends(get_auth_client)],
) -> str:
    """Return the authenticated user's UUID. The request body is never trusted for this."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise _unauthorized("Missing authentication token")

    try:
        result = client.auth.get_user(credentials.credentials)
    except Exception:
        logger.warning("Supabase rejected an access token")
        raise _unauthorized("Invalid authentication token") from None

    user_id = _user_id_from_auth_response(result)
    if user_id is None:
        raise _unauthorized("Invalid authentication token")
    return user_id
