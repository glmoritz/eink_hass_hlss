"""Shared-key JWTs between LLSS and this HLSS (same scheme as eink_lichess_hlss)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from hass_hlss.config import get_settings

_bearer = HTTPBearer(auto_error=False)
_TOKEN_TYPES = {"llss_admin", "instance_access"}


def _key() -> str:
    key = get_settings().hlss_shared_key
    if not key:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "HLSS_SHARED_KEY is not configured")
    return key


def create_llss_token(token_type: str, subject: str | None = None) -> str:
    if token_type not in _TOKEN_TYPES:
        raise ValueError(f"invalid token type: {token_type}")
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=get_settings().llss_token_ttl_seconds)).timestamp()),
    }
    if subject:
        payload["sub"] = subject
    return jwt.encode(payload, _key(), algorithm="HS256")


def require_llss_auth(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict[str, Any]:
    if not creds or creds.scheme.lower() != "bearer":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")
    try:
        payload = jwt.decode(creds.credentials, _key(), algorithms=["HS256"])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "token expired") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token") from exc
    if (payload.get("type") or payload.get("token_type")) not in _TOKEN_TYPES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "invalid token type")
    return payload
