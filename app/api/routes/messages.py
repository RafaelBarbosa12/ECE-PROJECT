"""Authenticated endpoints for the current user's messages."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.core.security import get_current_user_id
from app.schemas.message import MessageCreate, MessageResponse
from app.services.message_service import MessageService, get_message_service

router = APIRouter(prefix="/messages", tags=["messages"])

_AUTH_ERRORS = {
    401: {"description": "Missing or invalid authentication token"},
    403: {"description": "Unauthorized access"},
    500: {"description": "Unexpected server or database error"},
}


@router.get(
    "",
    response_model=list[MessageResponse],
    summary="List messages",
    responses=_AUTH_ERRORS,
)
def list_messages(
    user_id: Annotated[str, Depends(get_current_user_id)],
    service: Annotated[MessageService, Depends(get_message_service)],
) -> list[MessageResponse]:
    """Return the authenticated user's chat history, oldest message first."""
    return service.list_messages(user_id)


@router.post(
    "",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Save a message",
    responses={
        **_AUTH_ERRORS,
        422: {"description": "Invalid message data"},
    },
)
def create_message(
    payload: MessageCreate,
    user_id: Annotated[str, Depends(get_current_user_id)],
    service: Annotated[MessageService, Depends(get_message_service)],
) -> MessageResponse:
    """Save a message for the authenticated user."""
    return service.create_message(user_id, payload)


@router.delete(
    "",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete all messages",
    responses=_AUTH_ERRORS,
)
def delete_messages(
    user_id: Annotated[str, Depends(get_current_user_id)],
    service: Annotated[MessageService, Depends(get_message_service)],
) -> Response:
    """Delete every message owned by the authenticated user."""
    service.delete_messages(user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
