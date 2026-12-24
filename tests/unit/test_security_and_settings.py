from __future__ import annotations

from datetime import timedelta

import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import (
    create_token,
    decode_token,
    hash_password,
    verify_password,
)
from tests.constants import FIXED_NOW


def test_password_hash_and_verify():
    stored = hash_password("correct horse battery staple")
    assert stored.startswith("scrypt$")
    assert "correct horse" not in stored
    assert verify_password("correct horse battery staple", stored) is True
    assert verify_password("wrong password", stored) is False
    assert verify_password("anything", "not-a-valid-hash") is False


def test_token_roundtrip_and_tamper_detection():
    token, expires_at = create_token(
        "customer-public-id",
        "customer",
        expires_delta=timedelta(days=1),
        extra={"kind": "guest"},
    )
    claims = decode_token(token, expected_type="customer")
    assert claims.subject == "customer-public-id"
    assert claims.token_type == "customer"
    assert claims.expires_at == expires_at
    assert claims.extra["kind"] == "guest"

    # 错误类型
    with pytest.raises(AppError) as exc:
        decode_token(token, expected_type="admin")
    assert exc.value.code == "UNAUTHORIZED"

    # 篡改签名 / 伪造载荷
    payload, signature = token.split(".")
    tampered_signature = payload + "." + signature[:-2] + ("AA" if not signature.endswith("AA") else "BB")
    with pytest.raises(AppError):
        decode_token(tampered_signature, expected_type="customer")
    with pytest.raises(AppError):
        decode_token("not-a-token", expected_type="customer")


def test_expired_token_is_rejected():
    token, _ = create_token(
        "someone", "customer", expires_delta=timedelta(seconds=-5), now=FIXED_NOW - timedelta(minutes=1)
    )
    with pytest.raises(AppError) as exc:
        decode_token(token, expected_type="customer")
    assert exc.value.code == "UNAUTHORIZED"
    assert exc.value.http_status == 401


def _settings_kwargs(**overrides):
    base = {
        "secret_key": "unit-test-secret-key-0123456789",
        "database_url": "mysql+pymysql://user:pass@127.0.0.1:3306/fake_db?charset=utf8mb4",
        "migration_database_url": None,
        "test_database_url": None,
        "test_migration_database_url": None,
    }
    base.update(overrides)
    return base


def test_mock_payment_requires_both_environment_and_mode():
    assert Settings(**_settings_kwargs(environment="development", payment_mode="mock")).mock_payment_enabled is True
    assert Settings(**_settings_kwargs(environment="test", payment_mode="mock")).mock_payment_enabled is True
    assert Settings(**_settings_kwargs(environment="development", payment_mode="disabled")).mock_payment_enabled is False
    # 即使误配 PAYMENT_MODE=mock，生产环境也必须不可用
    production = Settings(**_settings_kwargs(environment="production", payment_mode="mock"))
    assert production.mock_payment_enabled is False
    assert production.demo_seed_allowed is False
    assert production.is_production is True
    assert (
        Settings(**_settings_kwargs(environment="production", payment_mode="disabled")).mock_payment_enabled
        is False
    )
