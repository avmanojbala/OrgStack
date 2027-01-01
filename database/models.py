"""Plain data models. Non-sensitive metadata only: secrets live in the OS keyring (Phase 3)."""

from __future__ import annotations

from dataclasses import dataclass, field

ORG_TYPES: dict[str, str] = {
    "Production": "https://login.salesforce.com",
    "Sandbox": "https://test.salesforce.com",
    "Developer Edition": "https://login.salesforce.com",
    "Custom Domain": "",
}

AUTH_FLOWS = (
    "Authorization Code + PKCE",
    "JWT Bearer",
    "Client Credentials",
    "Username-Password (legacy)",
    "Session ID (paste)",
)
SESSION_ID_FLOW = "Session ID (paste)"

STATUS_NOT_AUTHENTICATED = "not_authenticated"
STATUS_CONNECTED = "connected"
STATUS_ERROR = "error"


@dataclass
class Org:
    name: str
    org_type: str = "Production"
    login_url: str = "https://login.salesforce.com"
    auth_flow: str = AUTH_FLOWS[0]
    client_id: str = ""          # Consumer Key – identifier, not a secret
    username: str = ""
    callback_url: str = "http://localhost:8080/callback"
    scopes: str = "api refresh_token"
    audience: str = ""
    api_version: str = "v62.0"
    # Filled in after a successful authentication (Phase 3).
    org_id: str = ""
    instance_url: str = ""
    auth_username: str = ""
    status: str = STATUS_NOT_AUTHENTICATED
    id: int | None = field(default=None)
