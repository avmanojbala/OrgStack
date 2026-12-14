"""JWT Bearer flow assertion builder (RS256)."""

from __future__ import annotations

import time

import jwt
from cryptography.hazmat.primitives import serialization

from integrations.oauth import AuthError


def build_assertion(
    client_id: str, username: str, audience: str, private_key_pem: str, lifetime_s: int = 180
) -> str:
    """Sign a short-lived assertion. Salesforce requires exp within 3 minutes."""
    try:
        key = serialization.load_pem_private_key(private_key_pem.strip().encode(), password=None)
    except (ValueError, TypeError) as exc:
        raise AuthError(
            "The private key could not be read. Use an unencrypted PEM (BEGIN PRIVATE KEY / "
            "BEGIN RSA PRIVATE KEY)."
        ) from exc
    claims = {
        "iss": client_id,
        "sub": username,
        "aud": audience.rstrip("/"),
        "exp": int(time.time()) + lifetime_s,
    }
    return jwt.encode(claims, key, algorithm="RS256")
