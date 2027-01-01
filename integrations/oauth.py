"""Salesforce OAuth 2.0 protocol helpers (no UI, no storage).

All functions take an ``httpx.Client`` so TLS verification stays at the httpx
default (enabled) and tests can inject a mock transport.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

from security.redact import redact

TOKEN_PATH = "/services/oauth2/token"
AUTHORIZE_PATH = "/services/oauth2/authorize"
REVOKE_PATH = "/services/oauth2/revoke"
USERINFO_PATH = "/services/oauth2/userinfo"


class AuthError(Exception):
    """Authentication failed. The message is already redacted and user-readable."""


@dataclass(frozen=True)
class TokenSet:
    access_token: str
    instance_url: str
    refresh_token: str = ""
    scope: str = ""
    token_type: str = "Bearer"
    issued_at: float = 0.0

    def __repr__(self) -> str:  # never leak tokens through repr/logging
        return f"TokenSet(instance_url={self.instance_url!r}, scope={self.scope!r})"


# -- PKCE -------------------------------------------------------------------
def generate_pkce() -> tuple[str, str]:
    """Return (code_verifier, S256 code_challenge) per RFC 7636."""
    verifier = secrets.token_urlsafe(64)  # 86 chars, within the 43-128 limit
    return verifier, pkce_challenge(verifier)


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def build_authorize_url(
    login_url: str, client_id: str, redirect_uri: str, scopes: str, state: str, challenge: str
) -> str:
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": scopes,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    return f"{login_url.rstrip('/')}{AUTHORIZE_PATH}?{query}"


# -- token endpoint -----------------------------------------------------------
def _post_token(client: httpx.Client, login_url: str, data: dict[str, str], old_refresh: str = "") -> TokenSet:
    url = f"{login_url.rstrip('/')}{TOKEN_PATH}"
    try:
        resp = client.post(url, data=data, headers={"Accept": "application/json"})
    except httpx.HTTPError as exc:
        raise AuthError(redact(f"Could not reach {login_url}: {exc.__class__.__name__}: {exc}")) from exc
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if resp.status_code != 200 or "access_token" not in body:
        err = body.get("error", f"HTTP {resp.status_code}")
        desc = body.get("error_description", "")
        raise AuthError(redact(_hint(err, desc, data.get("grant_type", ""))))
    issued = float(body["issued_at"]) / 1000 if "issued_at" in body else time.time()
    return TokenSet(
        access_token=body["access_token"],
        instance_url=body.get("instance_url", ""),
        refresh_token=body.get("refresh_token", old_refresh),
        scope=body.get("scope", ""),
        token_type=body.get("token_type", "Bearer"),
        issued_at=issued,
    )


def _hint(error: str, description: str, grant: str) -> str:
    msg = f"{error}: {description}" if description else error
    hints = {
        ("invalid_grant", "urn:ietf:params:oauth:grant-type:jwt-bearer"):
            "Check the user is pre-authorized for the Connected App, the certificate matches the "
            "private key, and the audience/login URL is correct for this org.",
        ("invalid_client_id", ""): "The Consumer Key was not found. Check it and the login URL.",
        ("invalid_client", ""): "Consumer Key/Secret rejected. Check the Connected App settings.",
        ("unsupported_grant_type", "client_credentials"):
            "Client Credentials requires a My Domain login URL and the flow enabled on the Connected App.",
    }
    for (code, g), hint in hints.items():
        if error == code and g in ("", grant):
            return f"{msg}\n\nHint: {hint}"
    return msg


def exchange_code(
    client: httpx.Client, login_url: str, client_id: str, redirect_uri: str,
    code: str, verifier: str, client_secret: str = "",
) -> TokenSet:
    data = {
        "grant_type": "authorization_code", "code": code, "client_id": client_id,
        "redirect_uri": redirect_uri, "code_verifier": verifier,
    }
    if client_secret:
        data["client_secret"] = client_secret
    return _post_token(client, login_url, data)


def refresh_access_token(
    client: httpx.Client, login_url: str, client_id: str, refresh_token: str, client_secret: str = ""
) -> TokenSet:
    data = {"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": client_id}
    if client_secret:
        data["client_secret"] = client_secret
    return _post_token(client, login_url, data, old_refresh=refresh_token)


def client_credentials(client: httpx.Client, login_url: str, client_id: str, client_secret: str) -> TokenSet:
    data = {"grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret}
    return _post_token(client, login_url, data)


def jwt_bearer(client: httpx.Client, login_url: str, assertion: str) -> TokenSet:
    data = {"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion}
    return _post_token(client, login_url, data)


def username_password(
    client: httpx.Client, login_url: str, client_id: str, client_secret: str,
    username: str, password_and_token: str,
) -> TokenSet:
    data = {
        "grant_type": "password", "client_id": client_id, "client_secret": client_secret,
        "username": username, "password": password_and_token,
    }
    return _post_token(client, login_url, data)


def revoke(client: httpx.Client, login_url: str, token: str) -> None:
    """Best-effort revocation; failures are ignored (token may already be invalid)."""
    try:
        client.post(f"{login_url.rstrip('/')}{REVOKE_PATH}", data={"token": token})
    except httpx.HTTPError:
        pass


def fetch_userinfo(client: httpx.Client, instance_url: str, access_token: str) -> dict:
    """Validate the token and return org/user identity (organization_id, preferred_username…)."""
    try:
        resp = client.get(
            f"{instance_url.rstrip('/')}{USERINFO_PATH}",
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        )
    except httpx.HTTPError as exc:
        raise AuthError(redact(f"Token validation failed: {exc.__class__.__name__}")) from exc
    if resp.status_code != 200:
        raise AuthError(f"Token validation failed (HTTP {resp.status_code}).")
    return resp.json()


def fetch_org_identity(client: httpx.Client, instance_url: str, session_id: str, api_version: str) -> dict:
    """Validate a pasted session ID by running a trivial query; best-effort username lookup.

    Returns ``{"organization_id": ..., "preferred_username": ...}``. Raises AuthError with a
    message that never contains the session ID.
    """
    base = instance_url.rstrip("/")
    headers = {"Authorization": f"Bearer {session_id}", "Accept": "application/json"}
    try:
        resp = client.get(
            f"{base}/services/data/{api_version}/query",
            params={"q": "SELECT Id FROM Organization LIMIT 1"},
            headers=headers,
        )
    except httpx.HTTPError as exc:
        raise AuthError(redact(f"Could not reach the org: {exc.__class__.__name__}")) from exc
    if resp.status_code == 401:
        raise AuthError("The session ID was rejected (expired or invalid, or for a different org URL).")
    if resp.status_code == 403:
        raise AuthError("This session ID is not allowed to use the API (e.g. a UI-only session).")
    if resp.status_code != 200:
        raise AuthError(f"Session validation failed (HTTP {resp.status_code}).")
    try:
        org_id = resp.json()["records"][0]["Id"]
    except (ValueError, KeyError, IndexError, TypeError):
        org_id = ""
    username = ""
    try:  # optional: not every session carries the identity scope
        info = client.get(f"{base}{USERINFO_PATH}", headers=headers)
        if info.status_code == 200:
            data = info.json()
            username = data.get("preferred_username", "") or data.get("email", "")
    except (httpx.HTTPError, ValueError):
        pass
    return {"organization_id": org_id, "preferred_username": username}
