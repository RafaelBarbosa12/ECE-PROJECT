"""Message rules for the single continuous chat history of one user."""

from typing import Annotated

from fastapi import Depends
from pydantic import ValidationError

from app.repositories.message_repository import (
    MessageRepository,
    MessageStoreError,
    get_message_repository,
)
from app.schemas.message import MessageCreate, MessageResponse


class OwnershipError(Exception):
    """A row is not owned by the authenticated user."""


class MessageService:
    def __init__(self, repository: MessageRepository) -> None:
        self._repository = repository

    def list_messages(self, user_id: str) -> list[MessageResponse]:
        rows = self._repository.list_by_user(user_id)
        messages = [self._to_owned_message(user_id, row) for row in rows]
        messages.sort(key=lambda message: message.created_at)
        return messages

    def create_message(self, user_id: str, payload: MessageCreate) -> MessageResponse:
        row = self._repository.create(user_id, payload.role, payload.content)
        return self._to_owned_message(user_id, row)

    def delete_messages(self, user_id: str) -> None:
        rows = self._repository.delete_by_user(user_id)
        for row in rows:
            # Some delete responses omit columns. A present owner must still match.
            if "user_id" in row:
                self._ensure_owner(user_id, row)

    def _to_owned_message(self, user_id: str, row: dict) -> MessageResponse:
        self._ensure_owner(user_id, row)
        try:
            return MessageResponse.model_validate(row)
        except ValidationError as exc:
            raise MessageStoreError("Database operation failed") from exc

    @staticmethod
    def _ensure_owner(user_id: str, row: dict) -> None:
        owner_id = row.get("user_id")
        if owner_id is None or str(owner_id) != str(user_id):
            raise OwnershipError


def get_message_service(
    repository: Annotated[MessageRepository, Depends(get_message_repository)],
) -> MessageService:
    return MessageService(repository)
