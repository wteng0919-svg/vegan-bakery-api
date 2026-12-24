"""应用配置：全部来自环境变量 / 本地 .env，代码中不写死凭据或域名。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    environment: Literal["development", "test", "production"] = "development"
    app_name: str = "素屿·暖焙 API"
    api_prefix: str = "/api/v1"
    timezone: str = "Asia/Shanghai"

    database_url: str
    migration_database_url: str | None = None
    test_database_url: str | None = None
    test_migration_database_url: str | None = None

    secret_key: str
    payment_mode: Literal["mock", "disabled", "wechat"] = "disabled"
    order_reservation_minutes: int = 15

    cors_origins: str = ""
    customer_token_ttl_days: int = 30
    admin_token_ttl_minutes: int = 120

    admin_bootstrap_username: str | None = None
    admin_bootstrap_password: str | None = None

    log_level: str = "INFO"

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        ZoneInfo(value)  # 无效时区在启动阶段直接报错
        return value

    @field_validator("secret_key")
    @classmethod
    def _validate_secret(cls, value: str) -> str:
        if len(value) < 16:
            raise ValueError("SECRET_KEY 至少需要 16 个字符")
        return value

    @field_validator("order_reservation_minutes")
    @classmethod
    def _validate_reservation(cls, value: int) -> int:
        if value < 1 or value > 24 * 60:
            raise ValueError("ORDER_RESERVATION_MINUTES 必须在 1 到 1440 之间")
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def mock_payment_enabled(self) -> bool:
        """模拟支付仅在 development/test 且显式 PAYMENT_MODE=mock 时可用。

        生产环境即使误配 PAYMENT_MODE=mock 也视为不可用（双重保护）。
        """
        return self.environment in ("development", "test") and self.payment_mode == "mock"

    @property
    def demo_seed_allowed(self) -> bool:
        return self.environment in ("development", "test")


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
