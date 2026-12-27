"""FastAPI 应用入口：统一错误处理、CORS、访问日志与路由注册。"""

from __future__ import annotations

import time
from collections.abc import Callable

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.router import api_router
from app.core import clock
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import configure_logging, get_logger
from app.modules.catalog.media import resolve_public_media_file

logger = get_logger(__name__)


def _error_response(status_code: int, code: str, message: str, field: str | None = None, details=None):
    return JSONResponse(
        status_code=status_code,
        content={"code": code, "message": message, "field": field, "details": details or {}},
    )


class AccessLogMiddleware(BaseHTTPMiddleware):
    """只记录方法、路径、状态码、耗时，不记录请求体、查询串或令牌。"""

    async def dispatch(self, request: Request, call_next: Callable):
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001
            elapsed_ms = (time.perf_counter() - start) * 1000
            # 不记录异常文本/堆栈，避免连接串或凭据进入日志
            logger.error(
                "request failed %s %s error_type=%s duration_ms=%.1f",
                request.method,
                request.url.path,
                type(exc).__name__,
                elapsed_ms,
            )
            raise
        elapsed_ms = (time.perf_counter() - start) * 1000
        logger.info(
            "%s %s -> %s %.1fms",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
        return response


def _first_validation_field(errors: list[dict]) -> str | None:
    if not errors:
        return None
    loc = errors[0].get("loc") or ()
    parts = [str(part) for part in loc if part not in ("body", "query", "path", "header")]
    if not parts:
        return None
    # 列表索引（如 items.0.quantity）取字段名
    for part in reversed(parts):
        if not part.isdigit():
            return part
    return None


def create_app() -> FastAPI:
    configure_logging()
    settings = get_settings()
    app = FastAPI(
        title=f"{settings.app_name} · 顾客端与管理端接口",
        version="0.1.0",
        description=(
            "素屿·暖焙烘焙商城后端 MVP。金额单位为整数分；时间为带时区的 UTC ISO 时间戳；"
            "接口统一位于 /api/v1 下。模拟支付仅在 development/test 且 PAYMENT_MODE=mock 时可用。"
        ),
        docs_url="/docs",
        redoc_url=None,
        openapi_url="/openapi.json",
    )

    app.add_middleware(AccessLogMiddleware)
    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
        )

    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.to_dict())

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        field = _first_validation_field(errors)
        safe_errors = [
            {"field": _first_validation_field([err]), "type": str(err.get("type", ""))}
            for err in errors[:10]
        ]
        return _error_response(
            422,
            "VALIDATION_ERROR",
            "请求参数校验失败，请检查填写内容",
            field=field,
            details={"errors": safe_errors},
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return _error_response(404, "NOT_FOUND", "接口不存在")
        if exc.status_code == 405:
            return _error_response(405, "METHOD_NOT_ALLOWED", "请求方法不被允许")
        if exc.status_code == 401:
            return _error_response(401, "UNAUTHORIZED", "请先登录")
        if exc.status_code == 403:
            return _error_response(403, "FORBIDDEN", "没有权限执行该操作")
        return _error_response(exc.status_code, "VALIDATION_ERROR", "请求无法处理")

    @app.exception_handler(SQLAlchemyError)
    async def handle_db_error(_: Request, exc: SQLAlchemyError) -> JSONResponse:
        # 只记录异常类型，不记录 SQL / 连接串 / 堆栈；更不返回给顾客
        logger.error("database error type=%s", type(exc).__name__)
        return _error_response(500, "INTERNAL_ERROR", "服务暂时不可用，请稍后再试")

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_: Request, exc: Exception) -> JSONResponse:
        logger.error("unhandled error type=%s", type(exc).__name__)
        return _error_response(500, "INTERNAL_ERROR", "服务暂时不可用，请稍后再试")

    @app.get("/", include_in_schema=False)
    def root() -> dict:
        return {
            "service": settings.app_name,
            "docs": "/docs",
            "apiPrefix": settings.api_prefix,
            "timestamp": clock.iso_utc(clock.utcnow()),
        }

    # 开发环境只读媒体访问；生产可由 Nginx 直接托管同一相对路径并保留安全响应头
    @app.api_route(
        f"{settings.media_url_prefix}/{{file_path:path}}",
        methods=["GET", "HEAD"],
        include_in_schema=False,
    )
    def serve_media(file_path: str) -> FileResponse:
        path, content_type = resolve_public_media_file(file_path)
        return FileResponse(
            path,
            media_type=content_type,
            headers={
                "Cache-Control": "public, max-age=31536000, immutable",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "Cross-Origin-Resource-Policy": "cross-origin",
            },
        )

    app.include_router(api_router, prefix=settings.api_prefix)
    return app


app = create_app()
