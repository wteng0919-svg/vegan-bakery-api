from __future__ import annotations

import os
from pathlib import Path

# 测试上传的图片写入独立临时目录，不污染项目 uploads/
if not os.environ.get("MEDIA_ROOT"):
    os.environ["MEDIA_ROOT"] = os.path.join(
        "/tmp", f"vegan-bakery-media-test-{os.getpid()}"
    )

# ---------------------------------------------------------------------------
# 重要：在导入任何 app 模块（尤其是 app.core.db）之前，把连接指向独立测试库。
# 测试库名必须以 _test 结尾，否则直接拒绝启动，避免误连业务库。
# ---------------------------------------------------------------------------
from app.core.config import get_settings
from sqlalchemy.engine import make_url

_boot_settings = get_settings()
if not _boot_settings.test_database_url or not _boot_settings.test_migration_database_url:
    raise RuntimeError("缺少 TEST_DATABASE_URL / TEST_MIGRATION_DATABASE_URL，无法运行测试")

_app_test_db = make_url(_boot_settings.test_database_url).database or ""
_mig_test_db = make_url(_boot_settings.test_migration_database_url).database or ""
if not (_app_test_db.endswith("_test") and _mig_test_db.endswith("_test")):
    raise RuntimeError("测试数据库名必须以 _test 结尾，拒绝执行")
if _app_test_db != _mig_test_db:
    raise RuntimeError("TEST_DATABASE_URL 与 TEST_MIGRATION_DATABASE_URL 必须指向同一个测试库")

os.environ["ENVIRONMENT"] = "test"
os.environ["PAYMENT_MODE"] = "mock"
os.environ["DATABASE_URL"] = _boot_settings.test_database_url
os.environ["MIGRATION_DATABASE_URL"] = _boot_settings.test_migration_database_url
os.environ["LOG_LEVEL"] = "WARNING"
get_settings.cache_clear()

import pytest  # noqa: E402

from app.core import clock  # noqa: E402
from tests.constants import FIXED_NOW  # noqa: E402

_settings = get_settings()


@pytest.fixture(scope="session", autouse=True)
def migrate_test_database():
    """只在独立测试库上执行 Alembic 迁移到 head。"""
    from alembic import command
    from alembic.config import Config

    project_root = Path(__file__).resolve().parents[1]
    cfg = Config(str(project_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(project_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", _settings.test_migration_database_url)
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
def frozen_now(monkeypatch):
    """固定 UTC 时钟，避免测试依赖真实日期 / 星期。"""
    monkeypatch.setattr(clock, "utcnow", lambda: FIXED_NOW)
    return FIXED_NOW


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
