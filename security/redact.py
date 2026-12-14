"""Scrub secrets from log lines and messages before they are shown or stored."""

from __future__ import annotations

import logging
import re

_KEYS = r"access_token|refresh_token|client_secret|assertion|code_verifier|password|authorization|sid|id_token"
_KV = re.compile(rf"(?i)\b({_KEYS})\b(\W{{1,4}})(Bearer\s+)?[^\s&\"',}}]+")
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=!-]{8,}")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]*")
_SFDC_TOKEN = re.compile(r"\b00D[A-Za-z0-9]{12,15}![A-Za-z0-9._]{10,}")
_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S)

MASK = "***"


def redact(text: str) -> str:
    text = _PEM.sub(MASK, text)
    text = _KV.sub(lambda m: f"{m.group(1)}{m.group(2)}{MASK}", text)
    text = _BEARER.sub(f"Bearer {MASK}", text)
    text = _JWT.sub(MASK, text)
    return _SFDC_TOKEN.sub(MASK, text)


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = ()
        return True


def install_log_redaction() -> None:
    """Attach the filter to every root handler (call after logging is configured)."""
    for handler in logging.getLogger().handlers:
        handler.addFilter(RedactingFilter())
