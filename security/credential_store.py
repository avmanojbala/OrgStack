"""Secret storage. The real implementation uses the OS keychain via ``keyring``."""

from __future__ import annotations

from typing import Protocol

CLIENT_SECRET = "client_secret"
PRIVATE_KEY = "private_key"
PASSWORD = "password"          # password + security token (legacy flow)
REFRESH_TOKEN = "refresh_token"
ALL_KINDS = (CLIENT_SECRET, PRIVATE_KEY, PASSWORD, REFRESH_TOKEN)

SERVICE_NAME = "orgstack"


class CredentialStoreError(RuntimeError):
    pass


class CredentialStore(Protocol):
    def get(self, org_id: int, kind: str) -> str | None: ...
    def set(self, org_id: int, kind: str, value: str) -> None: ...
    def delete(self, org_id: int, kind: str) -> None: ...


def _key(org_id: int, kind: str) -> str:
    return f"org:{org_id}:{kind}"


class KeyringCredentialStore:
    def __init__(self, service: str = SERVICE_NAME) -> None:
        self._service = service

    def get(self, org_id: int, kind: str) -> str | None:
        import keyring
        from keyring.errors import KeyringError

        try:
            return keyring.get_password(self._service, _key(org_id, kind))
        except KeyringError as exc:
            raise CredentialStoreError(f"Keychain read failed: {exc.__class__.__name__}") from exc

    def set(self, org_id: int, kind: str, value: str) -> None:
        import keyring
        from keyring.errors import KeyringError

        try:
            keyring.set_password(self._service, _key(org_id, kind), value)
        except KeyringError as exc:
            raise CredentialStoreError(f"Keychain write failed: {exc.__class__.__name__}") from exc

    def delete(self, org_id: int, kind: str) -> None:
        import keyring
        from keyring.errors import KeyringError, PasswordDeleteError

        try:
            keyring.delete_password(self._service, _key(org_id, kind))
        except PasswordDeleteError:
            pass  # nothing stored
        except KeyringError as exc:
            raise CredentialStoreError(f"Keychain delete failed: {exc.__class__.__name__}") from exc


class MemoryCredentialStore:
    """In-process store for tests (never persisted)."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def get(self, org_id: int, kind: str) -> str | None:
        return self._data.get(_key(org_id, kind))

    def set(self, org_id: int, kind: str, value: str) -> None:
        self._data[_key(org_id, kind)] = value

    def delete(self, org_id: int, kind: str) -> None:
        self._data.pop(_key(org_id, kind), None)


def delete_all(store: CredentialStore, org_id: int) -> None:
    for kind in ALL_KINDS:
        store.delete(org_id, kind)
