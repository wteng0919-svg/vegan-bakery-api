from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core import clock
from app.core.config import get_settings
from app.core.logging import get_logger

router = APIRouter(tags=["health"])
logger = get_logger(__name__)


@router.get("/health/live", summary="服务存活检查（不依赖数据库）")
def liveness() -> dict:
    settings = get_settings()
    return {
        "status": "alive",
        "service": settings.app_name,
        "environment": settings.environment,
        "timestamp": clock.iso_utc(clock.utcnow()),
    }


@router.get("/health", summary="健康检查（包含数据库连接状态）")
def health(db: Session = Depends(get_db)):
    settings = get_settings()
    db_connected = False
    try:
        db.execute(text("SELECT 1"))
        db_connected = True
    except Exception:  # noqa: BLE001 - 健康检查不暴露内部异常细节
        logger.warning("health check: database unavailable")
    payload = {
        "status": "ok" if db_connected else "degraded",
        "service": settings.app_name,
        "environment": settings.environment,
        "database": {"connected": db_connected},
        "timestamp": clock.iso_utc(clock.utcnow()),
    }
    if not db_connected:
        return JSONResponse(status_code=503, content=payload)
    return payload
