"""基础安全：密码哈希（stdlib scrypt）与 HMAC 签名 Bearer 令牌。

说明：这是内部签名令牌，不依赖第三方 JWT 库；后续接入微信登录时，
只需把微信会话映射到 customers 表并沿用同一签发逻辑。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from app.core import clock
from app.core.config import get_settings
from app.core.errors import AppError, unauthorized

TokenType = Literal["customer", "admin"]

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return "scrypt${}${}${}${}${}".format(
        _SCRYPT_N,
        _SCRYPT_R,
        _SCRYPT_P,
        _b64url_encode(salt),
        _b64url_encode(digest),
    )


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, n_str, r_str, p_str, salt_b64, digest_b64 = stored_hash.split("$")
        if scheme != "scrypt":
            return False
        salt = _b64url_decode(salt_b64)
        expected = _b64url_decode(digest_b64)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_str),
            r=int(r_str),
            p=int(p_str),
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


@dataclass(frozen=True)
class TokenClaims:
    subject: str
    token_type: str
    expires_at: datetime
    issued_at: datetime
    extra: dict[str, Any]


def create_token(
    subject: str,
    token_type: TokenType,
    *,
    expires_delta: timedelta,
    extra: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> tuple[str, datetime]:
    settings = get_settings()
    issued = clock.ensure_aware_utc(now or clock.utcnow())
    expires = issued + expires_delta
    payload: dict[str, Any] = {
        "sub": subject,
        "typ": token_type,
        "iat": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
        "jti": secrets.token_urlsafe(8),
    }
    if extra:
        payload.update(extra)
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    signature = hmac.new(
        settings.secret_key.encode("utf-8"),
        f"vbtoken.v1.{payload_b64}".encode("ascii"),
        hashlib.sha256,
    ).digest()
    token = f"{payload_b64}.{_b64url_encode(signature)}"
    return token, expires


def decode_token(token: str, *, expected_type: TokenType) -> TokenClaims:
    settings = get_settings()
    try:
        payload_b64, signature_b64 = token.split(".")
        expected_sig = hmac.new(
            settings.secret_key.encode("utf-8"),
            f"vbtoken.v1.{payload_b64}".encode("ascii"),
            hashlib.sha256,
        ).digest()
        if not hmac.compare_digest(expected_sig, _b64url_decode(signature_b64)):
            raise ValueError("bad signature")
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("bad payload")
        subject = payload.get("sub")
        token_type = payload.get("typ")
        exp = int(payload["exp"])
        iat = int(payload["iat"])
        if not isinstance(subject, str) or not subject or token_type != expected_type:
            raise ValueError("bad claims")
        now = clock.utcnow()
        if exp <= int(now.timestamp()):
            raise ValueError("expired")
        return TokenClaims(
            subject=subject,
            token_type=token_type,
            expires_at=datetime.fromtimestamp(exp, tz=timezone.utc),
            issued_at=datetime.fromtimestamp(iat, tz=timezone.utc),
            extra={k: v for k, v in payload.items() if k not in {"sub", "typ", "iat", "exp", "jti"}},
        )
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001 - 任何解析失败都按未授权处理
        raise unauthorized("登录状态无效或已过期，请重新登录") from exc
