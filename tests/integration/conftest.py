from __future__ import annotations

import pytest
from sqlalchemy import text

import app.models  # noqa: F401
from app.core.config import get_settings
from app.core.db import Base, SessionLocal, engine
from app.seed.service import seed_demo_data
from tests.constants import FIXED_NOW
from tests.helpers import make_guest


def _assert_test_database() -> None:
    database = engine.url.database or ""
    if not database.endswith("_test"):
        raise RuntimeError(f"拒绝在非测试库上执行清理：{database}")


@pytest.fixture(autouse=True)
def seeded_database(frozen_now):
    """每个集成测试前清空独立测试库并重新写入演示种子（仅限 *_test 库）。"""
    _assert_test_database()
    with engine.begin() as conn:
        conn.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(text(f"DELETE FROM `{table.name}`"))
        conn.execute(text("SET FOREIGN_KEY_CHECKS=1"))
    with SessionLocal() as session:
        seed_demo_data(session, now=FIXED_NOW, horizon_days=14, with_admin=True)
        session.commit()
    yield


@pytest.fixture
def guest(client):
    return make_guest(client)


@pytest.fixture
def guest_b(client):
    return make_guest(client)


@pytest.fixture
def admin_headers(client):
    settings = get_settings()
    response = client.post(
        "/api/v1/admin/auth/login",
        json={
            "username": settings.admin_bootstrap_username,
            "password": settings.admin_bootstrap_password,
        },
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}
