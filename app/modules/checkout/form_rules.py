"""联系人与地址表单校验（与前端 validation.ts 保持一致的文案与字段）。"""

from __future__ import annotations

import re

NAME_MAX_LENGTH = 20
PHONE_PATTERN = re.compile(r"^1[3-9]\d{9}$")
LOCAL_DETAIL_MIN = 5
LOCAL_DETAIL_MAX = 80
EXPRESS_DETAIL_MIN = 5
EXPRESS_DETAIL_MAX = 100
CITY_MAX = 20
DISTRICT_MAX = 20
TEXTAREA_MAX = 60

_CONTACT = "contact"
_PHONE = "phone"


def validate_contact_name(value: str | None) -> str | None:
    name = (value or "").strip()
    if not name:
        return "请填写联系人姓名"
    if len(name) > NAME_MAX_LENGTH:
        return f"姓名最多 {NAME_MAX_LENGTH} 个字"
    return None


def validate_phone(value: str | None) -> str | None:
    phone = (value or "").strip()
    if not phone:
        return "请填写手机号"
    if not PHONE_PATTERN.match(phone):
        return "请输入正确的 11 位手机号"
    return None


def validate_local_detail(value: str | None) -> str | None:
    detail = (value or "").strip()
    if not detail:
        return "请填写配送详细地址"
    if len(detail) < LOCAL_DETAIL_MIN:
        return f"详细地址至少 {LOCAL_DETAIL_MIN} 个字，请写清楼栋或门牌"
    if len(detail) > LOCAL_DETAIL_MAX:
        return f"详细地址最多 {LOCAL_DETAIL_MAX} 个字"
    return None


def validate_city(value: str | None) -> str | None:
    city = (value or "").strip()
    if not city:
        return "请填写城市"
    if len(city) > CITY_MAX:
        return f"城市最多 {CITY_MAX} 个字"
    return None


def validate_district(value: str | None) -> str | None:
    district = (value or "").strip()
    if not district:
        return "请填写区 / 县"
    if len(district) > DISTRICT_MAX:
        return f"区 / 县最多 {DISTRICT_MAX} 个字"
    return None


def validate_express_detail(value: str | None) -> str | None:
    detail = (value or "").strip()
    if not detail:
        return "请填写详细地址"
    if len(detail) < EXPRESS_DETAIL_MIN:
        return f"详细地址至少 {EXPRESS_DETAIL_MIN} 个字"
    if len(detail) > EXPRESS_DETAIL_MAX:
        return f"详细地址最多 {EXPRESS_DETAIL_MAX} 个字"
    return None
