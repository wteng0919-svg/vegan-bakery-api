"""FastAPI 公共依赖：数据库会话、顾客 / 管理员认证。

认证依赖使用独立短会话读取身份，避免把只读事务带入路由写事务。
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal, get_db
from app.core.errors import forbidden, unauthorized
from app.core.security import decode_token
from app.modules.admin.models import AdminUser
from app.modules.customers.models import Customer

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class CurrentCustomer:
    id: int
    public_id: str
    kind: str


@dataclass(frozen=True)
class CurrentAdmin:
    id: int
    username: str
    display_name: str
    role: str


def get_current_customer(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> CurrentCustomer:
    if credentials is None or not credentials.credentials:
        raise unauthorized("请先获取访客身份令牌")
    claims = decode_token(credentials.credentials, expected_type="customer")
    with SessionLocal() as session:
        customer = session.scalar(select(Customer).where(Customer.public_id == claims.subject))
        if customer is None:
            raise unauthorized("顾客身份无效，请重新获取令牌")
        return CurrentCustomer(id=customer.id, public_id=customer.public_id, kind=customer.kind)


def get_current_admin(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> CurrentAdmin:
    if credentials is None or not credentials.credentials:
        raise unauthorized("请先登录管理后台")
    claims = decode_token(credentials.credentials, expected_type="admin")
    with SessionLocal() as session:
        admin = session.scalar(select(AdminUser).where(AdminUser.username == claims.subject))
        if admin is None or not admin.is_active:
            raise unauthorized("管理员身份无效或已停用")
        return CurrentAdmin(
            id=admin.id, username=admin.username, display_name=admin.display_name, role=admin.role
        )


def require_admin_role(admin: CurrentAdmin) -> CurrentAdmin:
    if admin.role not in ("admin", "operator"):
        raise forbidden()
    return admin


__all__ = [
    "CurrentAdmin",
    "CurrentCustomer",
    "bearer_scheme",
    "clock",
    "get_current_admin",
    "get_current_customer",
    "get_db",
    "require_admin_role",
]
