"""统一时间工具：数据库存 UTC（naive DATETIME），业务日期按 Asia/Shanghai 计算。"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from app.core.config import get_settings

WEEKDAY_LABELS_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def utcnow() -> datetime:
    """当前 UTC 时间（带时区）。测试可通过 monkeypatch 替换本函数控制时间。"""
    return datetime.now(timezone.utc)


def utcnow_naive() -> datetime:
    """当前 UTC 时间（naive，用于 MySQL DATETIME 存储）。"""
    return utcnow().replace(tzinfo=None)


def local_tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def ensure_aware_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def to_local(dt: datetime) -> datetime:
    return ensure_aware_utc(dt).astimezone(local_tz())


def to_utc_naive(dt: datetime) -> datetime:
    return ensure_aware_utc(dt).astimezone(timezone.utc).replace(tzinfo=None)


def iso_utc(dt: datetime | None) -> str | None:
    """把 aware 或 naive(UTC) 时间格式化为带 Z 的 UTC ISO 时间戳。"""
    if dt is None:
        return None
    aware = ensure_aware_utc(dt)
    return aware.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def today_local(now: datetime | None = None) -> date:
    current = now if now is not None else utcnow()
    return to_local(current).date()


def now_local(now: datetime | None = None) -> datetime:
    current = now if now is not None else utcnow()
    return to_local(current)


def combine_local(date_value: date, hhmm: str) -> datetime:
    hour, minute = (int(part) for part in hhmm.split(":"))
    return datetime.combine(date_value, time(hour=hour, minute=minute), tzinfo=local_tz())


def add_days(date_value: date, delta: int) -> date:
    return date_value + timedelta(days=delta)


def weekday_index_sunday_first(date_value: date) -> int:
    """0=周日 … 6=周六（与前端 Date.getDay 一致）。"""
    return (date_value.weekday() + 1) % 7


def weekday_label_cn(date_value: date) -> str:
    return WEEKDAY_LABELS_CN[date_value.weekday()]


def date_with_weekday_cn(date_value: date) -> str:
    return f"{date_value.month}月{date_value.day}日 {weekday_label_cn(date_value)}"


def parse_date_key(value: str) -> date:
    return date.fromisoformat(value)
