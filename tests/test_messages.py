"""API and persistence tests for the single per-user message history."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.core.security import get_auth_client
from app.main import app
from app.repositories.message_repository import (
    MessageRepository,
    MessageStoreError,
    get_message_repository,
)
from app.services.message_service import MessageService, OwnershipError

USER_ID = "11111111-1111-1111-1111-111111111111"
OTHER_USER_ID = "22222222-2222-2222-2222-222222222222"
AUTH_HEADER = {"Authorization": "Bearer access-token-from-supabase"}


class FakeAuthClient:
    def __init__(self, user_id: str | None = USER_ID, error: Exception | None = None) -> None:
        self.user_id = user_id
        self.error = error
        self.tokens: list[str] = []

    def get_user(self, jwt: str):
        self.tokens.append(jwt)
        if self.error is not None:
            raise self.error
        if self.user_id is None:
            return SimpleNamespace(user=None)
        return SimpleNamespace(user=SimpleNamespace(id=self.user_id))


class FakeSupabase:
    def __init__(self, auth: FakeAuthClient) -> None:
        self.auth = auth


class InMemoryMessageRepository:
    """Test double that records which user id the API actually uses."""

    def __init__(self, rows: list[dict] | None = None, error: Exception | None = None) -> None:
        self.rows = list(rows or [])
        self.error = error
        self.listed_for: list[str] = []
        self.created: list[dict] = []
        self.deleted_for: list[str] = []

    def list_by_user(self, user_id: str) -> list[dict]:
        self.listed_for.append(user_id)
        if self.error is not None:
            raise self.error
        return [row for row in self.rows if row["user_id"] == user_id]

    def create(self, user_id: str, role: str, content: str) -> dict:
        if self.error is not None:
            raise self.error
        row = {
            "id": "33333333-3333-3333-3333-333333333333",
            "user_id": user_id,
            "role": role,
            "content": content,
            "created_at": "2024-05-01T12:00:00+00:00",
        }
        self.rows.append(row)
        self.created.append(row)
        return row

    def delete_by_user(self, user_id: str) -> list[dict]:
        self.deleted_for.append(user_id)
        if self.error is not None:
            raise self.error
        removed = [row for row in self.rows if row["user_id"] == user_id]
        self.rows = [row for row in self.rows if row["user_id"] != user_id]
        return removed


class LeakyMessageRepository(InMemoryMessageRepository):
    """Returns rows for every user, which the service must reject."""

    def list_by_user(self, user_id: str) -> list[dict]:
        self.listed_for.append(user_id)
        return list(self.rows)


def _message(user_id: str, content: str, created_at: str, role: str = "user") -> dict:
    return {
        "id": "33333333-3333-3333-3333-333333333333" if content == "older" else "44444444-4444-4444-4444-444444444444",
        "user_id": user_id,
        "role": role,
        "content": content,
        "created_at": created_at,
    }


@pytest.fixture
def auth() -> FakeAuthClient:
    return FakeAuthClient()


@pytest.fixture
def repository() -> InMemoryMessageRepository:
    return InMemoryMessageRepository(
        rows=[
            _message(USER_ID, "newer", "2024-06-01T00:00:00+00:00"),
            _message(USER_ID, "older", "2024-01-01T00:00:00+00:00"),
            _message(OTHER_USER_ID, "secret", "2024-01-01T00:00:00+00:00"),
        ]
    )


@pytest.fixture
def client(auth: FakeAuthClient, repository: InMemoryMessageRepository):
    app.dependency_overrides[get_auth_client] = lambda: FakeSupabase(auth)
    app.dependency_overrides[get_message_repository] = lambda: repository
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_health_does_not_require_authentication(client: TestClient, auth: FakeAuthClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert auth.tokens == []


def test_swagger_docs_are_available(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    schema = client.get("/openapi.json")
    assert schema.status_code == 200
    paths = schema.json()["paths"]
    assert "/health" in paths
    assert set(paths["/api/messages"]) == {"get", "post", "delete"}


def test_list_messages_requires_a_bearer_token(client: TestClient) -> None:
    missing = client.get("/api/messages")
    wrong_scheme = client.get("/api/messages", headers={"Authorization": "Basic abc"})

    assert missing.status_code == 401
    assert missing.json()["detail"] == "Missing authentication token"
    assert wrong_scheme.status_code == 401


def test_list_messages_rejects_an_invalid_token(client: TestClient, auth: FakeAuthClient) -> None:
    auth.error = RuntimeError("INTERNAL_AUTH_FAILURE_TOKEN")

    response = client.get("/api/messages", headers=AUTH_HEADER)

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid authentication token"
    assert "INTERNAL_AUTH_FAILURE_TOKEN" not in response.text
    assert auth.tokens == ["access-token-from-supabase"]


def test_list_messages_rejects_a_token_without_a_user(client: TestClient, auth: FakeAuthClient) -> None:
    auth.user_id = None

    response = client.get("/api/messages", headers=AUTH_HEADER)

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid authentication token"


def test_list_messages_returns_only_the_callers_history_oldest_first(
    client: TestClient,
    auth: FakeAuthClient,
    repository: InMemoryMessageRepository,
) -> None:
    response = client.get("/api/messages", headers=AUTH_HEADER)

    assert response.status_code == 200
    body = response.json()
    assert [item["content"] for item in body] == ["older", "newer"]
    assert {item["user_id"] for item in body} == {USER_ID}
    assert repository.listed_for == [USER_ID]
    assert auth.tokens == ["access-token-from-supabase"]


def test_list_messages_rejects_rows_owned_by_someone_else(client: TestClient) -> None:
    app.dependency_overrides[get_message_repository] = lambda: LeakyMessageRepository(
        rows=[_message(OTHER_USER_ID, "secret", "2024-01-01T00:00:00+00:00")]
    )

    response = client.get("/api/messages", headers=AUTH_HEADER)

    assert response.status_code == 403
    assert response.json()["detail"] == "Unauthorized access"
    assert "secret" not in response.text


def test_create_message_assigns_the_authenticated_user(
    client: TestClient,
    repository: InMemoryMessageRepository,
) -> None:
    response = client.post(
        "/api/messages",
        headers=AUTH_HEADER,
        json={"role": "user", "content": "What is project management?"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["user_id"] == USER_ID
    assert body["role"] == "user"
    assert body["content"] == "What is project management?"
    assert UUID(body["id"])
    stored = repository.created[0]
    assert stored["id"] == body["id"]
    assert stored["user_id"] == USER_ID
    assert stored["role"] == "user"
    assert stored["content"] == "What is project management?"
    assert set(stored) == {"id", "user_id", "role", "content", "created_at"}
    assert datetime.fromisoformat(stored["created_at"]) == datetime.fromisoformat(
        body["created_at"]
    )


def test_create_message_accepts_an_assistant_message(client: TestClient) -> None:
    response = client.post(
        "/api/messages",
        headers=AUTH_HEADER,
        json={"role": "assistant", "content": "Project management is the practice of leading work."},
    )

    assert response.status_code == 201
    assert response.json()["role"] == "assistant"
    assert response.json()["user_id"] == USER_ID


@pytest.mark.parametrize(
    "payload",
    [
        {"role": "system", "content": "Hello"},
        {"role": "user", "content": ""},
        {"role": "user", "content": "   "},
        {"role": "user"},
        {"content": "Hello"},
        {"role": "user", "content": "Hello", "user_id": OTHER_USER_ID},
        {"role": "user", "content": "Hello", "conversation_id": "abc"},
    ],
)
def test_create_message_rejects_invalid_bodies(client: TestClient, payload: dict) -> None:
    response = client.post("/api/messages", headers=AUTH_HEADER, json=payload)

    assert response.status_code == 422


def test_delete_messages_removes_only_the_authenticated_users_rows(
    client: TestClient,
    repository: InMemoryMessageRepository,
) -> None:
    response = client.delete("/api/messages", headers=AUTH_HEADER)

    assert response.status_code == 204
    assert response.content == b""
    assert repository.deleted_for == [USER_ID]
    assert [row["user_id"] for row in repository.rows] == [OTHER_USER_ID]


def test_create_message_requires_authentication(
    client: TestClient,
    repository: InMemoryMessageRepository,
) -> None:
    response = client.post(
        "/api/messages",
        json={"role": "user", "content": "What is project management?"},
    )

    assert response.status_code == 401
    assert repository.created == []


def test_delete_messages_requires_authentication(
    client: TestClient,
    repository: InMemoryMessageRepository,
) -> None:
    response = client.delete("/api/messages")

    assert response.status_code == 401
    assert repository.deleted_for == []
    assert len(repository.rows) == 3


def test_database_errors_do_not_leak_internal_details(
    client: TestClient,
    repository: InMemoryMessageRepository,
) -> None:
    repository.error = RuntimeError("INTERNAL_DB_FAILURE_TOKEN")

    response = client.get("/api/messages", headers=AUTH_HEADER)

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert "INTERNAL_DB_FAILURE_TOKEN" not in response.text


def _query_builder(data):
    builder = MagicMock()
    builder.select.return_value = builder
    builder.insert.return_value = builder
    builder.delete.return_value = builder
    builder.eq.return_value = builder
    builder.order.return_value = builder
    builder.execute.return_value = SimpleNamespace(data=data)
    client = MagicMock()
    client.table.return_value = builder
    return client, builder


def test_repository_scopes_every_operation_to_the_user_id() -> None:
    saved = _message(USER_ID, "Hello", "2024-01-01T00:00:00+00:00")
    client, builder = _query_builder([saved])
    repository = MessageRepository(client)

    assert repository.list_by_user(USER_ID) == [saved]
    client.table.assert_called_with("messages")
    builder.select.assert_called_once_with("id, user_id, role, content, created_at")
    builder.eq.assert_called_with("user_id", USER_ID)
    builder.order.assert_called_once_with("created_at", desc=False)

    client, builder = _query_builder([saved])
    created = MessageRepository(client).create(USER_ID, "user", "Hello")
    assert created == saved
    builder.insert.assert_called_once_with(
        {"user_id": USER_ID, "role": "user", "content": "Hello"}
    )

    client, builder = _query_builder([saved])
    deleted = MessageRepository(client).delete_by_user(USER_ID)
    assert deleted == [saved]
    builder.delete.assert_called_once_with()
    builder.eq.assert_called_once_with("user_id", USER_ID)


def test_repository_hides_supabase_errors() -> None:
    client, builder = _query_builder([])
    builder.execute.side_effect = RuntimeError("INTERNAL_DB_FAILURE_TOKEN")

    with pytest.raises(MessageStoreError) as caught:
        MessageRepository(client).list_by_user(USER_ID)

    assert str(caught.value) == "Database operation failed"
    assert "INTERNAL_DB_FAILURE_TOKEN" not in str(caught.value)


def test_repository_refuses_a_blank_user_id() -> None:
    repository = MessageRepository(MagicMock())

    with pytest.raises(MessageStoreError):
        repository.list_by_user("  ")
    with pytest.raises(MessageStoreError):
        repository.delete_by_user("")


def test_list_messages_is_empty_when_the_user_has_no_history(
    client: TestClient,
    repository: InMemoryMessageRepository,
) -> None:
    repository.rows.clear()

    response = client.get("/api/messages", headers=AUTH_HEADER)

    assert response.status_code == 200
    assert response.json() == []


def test_service_reports_a_foreign_deleted_row() -> None:
    repository = InMemoryMessageRepository()

    def delete_someone_else(_user_id: str) -> list[dict]:
        return [_message(OTHER_USER_ID, "secret", "2024-01-01T00:00:00+00:00")]

    repository.delete_by_user = delete_someone_else

    with pytest.raises(OwnershipError):
        MessageService(repository).delete_messages(USER_ID)


def test_create_message_timestamp_is_not_sent_by_the_client(client: TestClient) -> None:
    response = client.post(
        "/api/messages",
        headers=AUTH_HEADER,
        json={
            "role": "user",
            "content": "Hello",
            "created_at": "1999-01-01T00:00:00+00:00",
        },
    )

    assert response.status_code == 422
