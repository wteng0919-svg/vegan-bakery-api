from __future__ import annotations

from io import BytesIO
from typing import Any

from PIL import Image


def make_image_bytes(
    *,
    fmt: str = "PNG",
    size: tuple[int, int] = (64, 64),
    color: tuple[int, int, int] = (180, 120, 90),
    exif_orientation: int | None = None,
) -> bytes:
    image = Image.new("RGB", size, color)
    buffer = BytesIO()
    save_kwargs: dict[str, Any] = {}
    if exif_orientation is not None:
        exif = Image.Exif()
        exif[274] = exif_orientation
        save_kwargs["exif"] = exif
    image.save(buffer, format=fmt, **save_kwargs)
    return buffer.getvalue()


def make_guest(client) -> dict[str, Any]:
    response = client.post("/api/v1/auth/guest")
    assert response.status_code == 200, response.text
    data = response.json()
    return {
        "customerId": data["customerId"],
        "token": data["token"],
        "headers": {"Authorization": f"Bearer {data['token']}"},
    }


def bearer_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def guest_with_headers(headers: dict[str, str]) -> dict[str, Any]:
    """从已有 Authorization 头构造 helper 结构（并发测试中复用）。"""
    return {"headers": headers}


def get_slots(
    client,
    *,
    fulfillment: str,
    sku_ids: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    region_id: str | None = None,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"fulfillment": fulfillment}
    if sku_ids:
        params["skuIds"] = sku_ids
    if date_from:
        params["from"] = date_from
    if date_to:
        params["to"] = date_to
    if region_id:
        params["regionId"] = region_id
    response = client.get("/api/v1/availability/slots", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def pickup_draft(
    *,
    slot_id: str = "2026-06-18_1100",
    sku_id: str = "berry-6in",
    quantity: int = 1,
    customizations: dict[str, str] | None = None,
    client_request_id: str | None = "req-pickup-1",
    **overrides: Any,
) -> dict[str, Any]:
    draft: dict[str, Any] = {
        "channel": "local",
        "fulfillment": "pickup",
        "items": [
            {
                "skuId": sku_id,
                "quantity": quantity,
                "customizations": customizations or {},
            }
        ],
        "slotId": slot_id,
        "contact": {"name": "林小满", "phone": "13800000000"},
        "agreementAccepted": True,
    }
    if client_request_id is not None:
        draft["clientRequestId"] = client_request_id
    draft.update(overrides)
    return draft


def local_delivery_draft(
    *,
    region_id: str = "near",
    slot_id: str = "2026-06-18_1400",
    sku_id: str = "forest-6in",
    quantity: int = 1,
    detail: str = "演示路 18 号 2 单元 302 室",
    client_request_id: str | None = "req-delivery-1",
    **overrides: Any,
) -> dict[str, Any]:
    draft: dict[str, Any] = {
        "channel": "local",
        "fulfillment": "local_delivery",
        "items": [{"skuId": sku_id, "quantity": quantity, "customizations": {}}],
        "slotId": slot_id,
        "regionId": region_id,
        "contact": {"name": "周禾", "phone": "13900000000"},
        "address": {"regionId": region_id, "detail": detail},
        "agreementAccepted": True,
    }
    if client_request_id is not None:
        draft["clientRequestId"] = client_request_id
    draft.update(overrides)
    return draft


def express_draft(
    *,
    slot_id: str = "2026-06-18_ship",
    sku_id: str = "loaf-whole",
    quantity: int = 1,
    customizations: dict[str, str] | None = None,
    address: dict[str, str] | None = None,
    client_request_id: str | None = "req-express-1",
    **overrides: Any,
) -> dict[str, Any]:
    draft: dict[str, Any] = {
        "channel": "express",
        "fulfillment": "express",
        "items": [
            {
                "skuId": sku_id,
                "quantity": quantity,
                "customizations": customizations or {},
            }
        ],
        "slotId": slot_id,
        "contact": {"name": "苏禾", "phone": "13600000000"},
        "address": address
        or {
            "province": "陕西省",
            "city": "西安市",
            "district": "雁塔区",
            "detail": "演示路 1 号 3 单元 502 室",
        },
        "agreementAccepted": True,
    }
    if client_request_id is not None:
        draft["clientRequestId"] = client_request_id
    draft.update(overrides)
    return draft


def create_order(client, guest: dict[str, Any], draft: dict[str, Any]):
    return client.post("/api/v1/orders", json=draft, headers=guest["headers"])
