"""Read and write messages in Supabase.

The database client uses the service role key, which bypasses row level security.
Every method therefore requires the authenticated user id and applies it itself.
"""

import logging
from functools import lru_cache

from supabase import Client, create_client

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_MESSAGE_COLUMNS = "id, user_id, role, content, created_at"
_ALLOWED_ROLES = {"user", "assistant"}


class MessageStoreError(Exception):
    """A database operation failed. The message is safe to log and must stay generic."""


@lru_cache
def get_db_client() -> Client:
    """Service-role client. Never send this key to the frontend."""
    settings = get_settings()
    return create_client(settings.supabase_url, settings.supabase_service_role_key)


def _require_user_id(user_id: str) -> str:
    if not isinstance(user_id, str) or not user_id.strip():
        raise MessageStoreError("Database operation failed")
    return user_id


class MessageRepository:
    def __init__(self, client: Client) -> None:
        self._client = client

    def list_by_user(self, user_id: str) -> list[dict]:
        """Return one user's messages, oldest first."""
        owner_id = _require_user_id(user_id)
        query = (
            self._client.table("messages")
            .select(_MESSAGE_COLUMNS)
            .eq("user_id", owner_id)
            .order("created_at", desc=False)
        )
        return self._execute(query)

    def create(self, user_id: str, role: str, content: str) -> dict:
        """Insert a message owned by the authenticated user. Supabase sets id and created_at."""
        owner_id = _require_user_id(user_id)
        if role not in _ALLOWED_ROLES or not isinstance(content, str) or not content.strip():
            raise MessageStoreError("Database operation failed")

        query = self._client.table("messages").insert(
            {
                "user_id": owner_id,
                "role": role,
                "content": content,
            }
        )
        rows = self._execute(query)
        if len(rows) != 1:
            raise MessageStoreError("Database operation failed")
        return rows[0]

    def delete_by_user(self, user_id: str) -> list[dict]:
        """Delete every message owned by this user and no one else."""
        owner_id = _require_user_id(user_id)
        query = self._client.table("messages").delete().eq("user_id", owner_id)
        return self._execute(query)

    def _execute(self, query: object) -> list[dict]:
        try:
            response = query.execute()
        except Exception as exc:
            logger.exception("Supabase request failed")
            raise MessageStoreError("Database operation failed") from exc

        data = getattr(response, "data", None)
        if data is None:
            return []
        if isinstance(data, dict):
            return [data]
        return list(data)


def get_message_repository() -> MessageRepository:
    return MessageRepository(get_db_client())
