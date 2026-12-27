"""统一业务错误与 HTTP 状态码映射。

错误结构：{"code": ..., "message": ..., "field": ..., "details": {}}
错误码沿用前端 ServiceErrorCode 的业务含义，认证与管理端补充少量代码。
"""

from __future__ import annotations

from typing import Any

ERROR_HTTP_STATUS: dict[str, int] = {
    "NOT_FOUND": 404,
    "VALIDATION_ERROR": 422,
    "CART_EMPTY": 422,
    "FULFILLMENT_INVALID": 422,
    "ITEM_UNAVAILABLE": 409,
    "ITEM_CHANNEL_MISMATCH": 422,
    "ITEM_FULFILLMENT_MISMATCH": 422,
    "QUANTITY_LIMIT": 422,
    "CUSTOMIZATION_INVALID": 422,
    "REGION_REQUIRED": 422,
    "REGION_INVALID": 422,
    "SLOT_REQUIRED": 422,
    "SLOT_INVALID": 422,
    "SLOT_UNAVAILABLE": 409,
    "ORDER_CANCELLED": 409,
    "CANNOT_CANCEL": 409,
    "ALREADY_PAID": 409,
    "UNAUTHORIZED": 401,
    "FORBIDDEN": 403,
    "INVALID_TRANSITION": 409,
    "CONFLICT": 409,
    "FILE_TOO_LARGE": 413,
    "METHOD_NOT_ALLOWED": 405,
    "INTERNAL_ERROR": 500,
}


class AppError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        field: str | None = None,
        details: dict[str, Any] | None = None,
        http_status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.details = details or {}
        self.http_status = http_status or ERROR_HTTP_STATUS.get(code, 400)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "field": self.field,
            "details": self.details,
        }


def validation_error(message: str, field: str | None = None) -> AppError:
    return AppError("VALIDATION_ERROR", message, field=field)


def not_found(message: str, field: str | None = None) -> AppError:
    return AppError("NOT_FOUND", message, field=field)


def unauthorized(message: str = "请先登录") -> AppError:
    return AppError("UNAUTHORIZED", message, field="authorization")


def forbidden(message: str = "没有权限执行该操作") -> AppError:
    return AppError("FORBIDDEN", message)
