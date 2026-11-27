"""Request and response models for a user's single chat history."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

MessageRole = Literal["user", "assistant"]


class MessageCreate(BaseModel):
    """Payload for saving one message. The user id comes from the access token."""

    model_config = ConfigDict(extra="forbid")

    role: MessageRole
    content: str = Field(min_length=1)

    @field_validator("content")
    @classmethod
    def content_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("content must not be empty")
        return value


class MessageResponse(BaseModel):
    """Message row returned to the client."""

    id: UUID
    user_id: UUID
    role: MessageRole
    content: str
    created_at: datetime
