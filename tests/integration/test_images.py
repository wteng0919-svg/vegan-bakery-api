from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import create_app
from app.modules.catalog.models import ProductImage
from tests.constants import PICKUP_SLOT, PICKUP_SLOT_ALT
from tests.helpers import create_order, make_image_bytes, pickup_draft


def _post_image(
    client,
    headers,
    product_id,
    *,
    filename,
    fmt,
    size=(64, 64),
    content_type=None,
    alt_text=None,
    is_primary=None,
    exif_orientation=None,
):
    data = make_image_bytes(fmt=fmt, size=size, exif_orientation=exif_orientation)
    form = {}
    if alt_text is not None:
        form["altText"] = alt_text
    if is_primary is not None:
        form["isPrimary"] = str(is_primary).lower()
    return client.post(
        f"/api/v1/admin/products/{product_id}/images",
        headers=headers,
        files={"file": (filename, data, content_type or f"image/{fmt.lower()}")},
        data=form,
    )


def _media_files_count() -> int:
    root = get_settings().media_root_path / "products"
    if not root.exists():
        return 0
    return len([p for p in root.iterdir() if p.is_file()])


def test_image_upload_security_media_serving_and_order_lifecycle(
    client, guest, admin_headers
):
    product_id = "p-berry"
    before_files = _media_files_count()

    # 未授权：无令牌与顾客令牌都不能上传
    no_token = _post_image(client, {}, product_id, filename="a.png", fmt="PNG")
    assert no_token.status_code == 401
    assert no_token.json()["code"] == "UNAUTHORIZED"
    guest_upload = _post_image(
        client, guest["headers"], product_id, filename="a.png", fmt="PNG"
    )
    assert guest_upload.status_code == 401

    # 非法内容：SVG / HTML / 未知二进制 / 伪装扩展名
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    html = b"<html><script>alert(1)</script></html>"
    cases = [
        ("evil.svg", svg, "image/svg+xml"),
        ("evil.png", html, "image/png"),
        ("fake.jpg", b"not-an-image-at-all", "image/jpeg"),
        ("svg-disguised.png", svg, "image/png"),
        ("script.webp", b"#!/bin/sh\necho hi", "image/webp"),
    ]
    for filename, payload, content_type in cases:
        rejected = client.post(
            f"/api/v1/admin/products/{product_id}/images",
            headers=admin_headers,
            files={"file": (filename, payload, content_type)},
        )
        assert rejected.status_code == 422, (filename, rejected.text)
        assert rejected.json()["code"] == "VALIDATION_ERROR"
        assert rejected.json()["field"] == "file"

    # 真实内容但扩展名不匹配/不受支持
    png_bytes = make_image_bytes(fmt="PNG")
    mismatch = client.post(
        f"/api/v1/admin/products/{product_id}/images",
        headers=admin_headers,
        files={"file": ("photo.jpg", png_bytes, "image/jpeg")},
    )
    assert mismatch.status_code == 422
    assert mismatch.json()["field"] == "file"
    bad_ext = client.post(
        f"/api/v1/admin/products/{product_id}/images",
        headers=admin_headers,
        files={"file": ("photo.svg", png_bytes, "image/svg+xml")},
    )
    assert bad_ext.status_code == 422
    assert bad_ext.json()["field"] == "file"

    # 路径穿越文件名被拒绝
    traversal = client.post(
        f"/api/v1/admin/products/{product_id}/images",
        headers=admin_headers,
        files={"file": ("../../evil.png", png_bytes, "image/png")},
    )
    assert traversal.status_code == 422
    assert traversal.json()["code"] == "VALIDATION_ERROR"
    assert traversal.json()["field"] == "file"

    # 超过单文件大小限制：413 FILE_TOO_LARGE
    max_bytes = get_settings().media_max_upload_bytes
    oversized = client.post(
        f"/api/v1/admin/products/{product_id}/images",
        headers=admin_headers,
        files={"file": ("huge.png", b"\x89PNG\r\n\x1a\n" + b"0" * (max_bytes + 1), "image/png")},
    )
    assert oversized.status_code == 413
    assert oversized.json()["code"] == "FILE_TOO_LARGE"
    assert oversized.json()["field"] == "file"

    # 不存在的商品：404 且清理已写入的临时文件
    missing_product = _post_image(
        client, admin_headers, "no-such-product", filename="a.png", fmt="PNG"
    )
    assert missing_product.status_code == 404
    assert _media_files_count() == before_files

    # 合法图片：PNG 首图自动成为主图，文件随机命名且数据库只存相对路径
    first = _post_image(
        client,
        admin_headers,
        product_id,
        filename="第一张.png",
        fmt="PNG",
        alt_text="测试主图",
    )
    assert first.status_code == 201, first.text
    first_body = first.json()
    first_id = first_body["id"]
    first_url = first_body["url"]
    assert first_url.startswith("/media/products/")
    assert first_url.endswith(".png")
    assert "第一张" not in first_url
    assert first_body["altText"] == "测试主图"
    assert first_body["sortOrder"] == 1
    assert first_body["isPrimary"] is True
    assert first_body["contentType"] == "image/png"
    assert first_body["width"] == 64 and first_body["height"] == 64
    assert first_body["sizeBytes"] > 0
    with SessionLocal() as session:
        row = session.get(ProductImage, first_id)
        assert row is not None
        assert row.file_path.startswith("products/")
        assert not row.file_path.startswith("/")
        assert "uploads" not in row.file_path
        assert row.is_active is True

    # JPEG：纠正 EXIF 方向并缩放到网页尺寸（最长边 <= 1600）
    jpeg = _post_image(
        client,
        admin_headers,
        product_id,
        filename="large.jpeg",
        fmt="JPEG",
        size=(3000, 2000),
        exif_orientation=6,
        alt_text="大图",
    )
    assert jpeg.status_code == 201, jpeg.text
    jpeg_body = jpeg.json()
    assert jpeg_body["url"].endswith(".jpg")
    assert jpeg_body["contentType"] == "image/jpeg"
    assert jpeg_body["isPrimary"] is False
    assert jpeg_body["sortOrder"] == 2
    assert jpeg_body["width"] <= 1600 and jpeg_body["height"] <= 1600
    assert jpeg_body["height"] == 1600 and jpeg_body["width"] == 1067

    # WebP
    webp = _post_image(
        client, admin_headers, product_id, filename="cake.webp", fmt="WEBP"
    )
    assert webp.status_code == 201, webp.text
    webp_body = webp.json()
    assert webp_body["url"].endswith(".webp")
    assert webp_body["contentType"] == "image/webp"
    assert webp_body["sortOrder"] == 3

    # 显式上传为主图会切换原主图
    fourth = _post_image(
        client,
        admin_headers,
        product_id,
        filename="fourth.png",
        fmt="PNG",
        is_primary=True,
    )
    assert fourth.status_code == 201, fourth.text
    fourth_id = fourth.json()["id"]

    listed = client.get(
        f"/api/v1/admin/products/{product_id}/images", headers=admin_headers
    )
    assert listed.status_code == 200
    images = listed.json()
    assert len(images) == 4
    primaries = [img for img in images if img["isPrimary"]]
    assert len(primaries) == 1
    assert primaries[0]["id"] == fourth_id
    assert [img["sortOrder"] for img in images] == [1, 2, 3, 4]

    # 媒体访问：无认证、正确 Content-Type 与安全头；重复请求及新应用实例仍可读（持久化）
    media = client.get(first_url)
    assert media.status_code == 200
    assert media.headers["content-type"].startswith("image/png")
    assert media.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in media.headers["content-security-policy"]
    assert "immutable" in media.headers["cache-control"]
    assert media.content
    again = client.get(first_url)
    assert again.status_code == 200 and again.content == media.content
    with TestClient(create_app()) as fresh_client:
        fresh = fresh_client.get(first_url)
        assert fresh.status_code == 200
        assert fresh.content == media.content
    head = client.head(first_url)
    assert head.status_code == 200
    assert head.headers["content-type"].startswith("image/png")
    media_missing = client.get("/media/products/not-found-file.png")
    assert media_missing.status_code == 404
    assert media_missing.json()["code"] == "NOT_FOUND"

    # 修改说明/排序/主图：排序结果确定且可重复
    patch = client.patch(
        f"/api/v1/admin/products/{product_id}/images/{first_id}",
        headers=admin_headers,
        json={"altText": "更新后的说明", "sortOrder": 9},
    )
    assert patch.status_code == 200, patch.text
    assert patch.json()["altText"] == "更新后的说明"
    assert patch.json()["sortOrder"] == 9
    order_after_patch = [
        img["id"]
        for img in client.get(
            f"/api/v1/admin/products/{product_id}/images", headers=admin_headers
        ).json()
    ]
    assert order_after_patch[-1] == first_id
    assert order_after_patch == [
        img["id"]
        for img in client.get(
            f"/api/v1/admin/products/{product_id}/images", headers=admin_headers
        ).json()
    ]
    switch_primary = client.patch(
        f"/api/v1/admin/products/{product_id}/images/{webp_body['id']}",
        headers=admin_headers,
        json={"isPrimary": True},
    )
    assert switch_primary.status_code == 200
    assert switch_primary.json()["isPrimary"] is True
    listed_after_switch = client.get(
        f"/api/v1/admin/products/{product_id}/images", headers=admin_headers
    ).json()
    assert [img["id"] for img in listed_after_switch if img["isPrimary"]] == [webp_body["id"]]

    # 未授权修改/移除
    guest_patch = client.patch(
        f"/api/v1/admin/products/{product_id}/images/{first_id}",
        headers=guest["headers"],
        json={"altText": "越权"},
    )
    assert guest_patch.status_code == 401
    guest_delete = client.delete(
        f"/api/v1/admin/products/{product_id}/images/{first_id}",
        headers=guest["headers"],
    )
    assert guest_delete.status_code == 401
    no_auth_delete = client.delete(
        f"/api/v1/admin/products/{product_id}/images/{first_id}"
    )
    assert no_auth_delete.status_code == 401

    # 整组重排：必须覆盖当前全部展示图片且不重复
    active_ids = [img["id"] for img in listed_after_switch]
    reversed_ids = list(reversed(active_ids))
    reorder = client.put(
        f"/api/v1/admin/products/{product_id}/images/order",
        headers=admin_headers,
        json={"imageIds": reversed_ids},
    )
    assert reorder.status_code == 200, reorder.text
    assert [img["id"] for img in reorder.json()] == reversed_ids
    assert [img["sortOrder"] for img in reorder.json()] == [1, 2, 3, 4]
    repeat = client.put(
        f"/api/v1/admin/products/{product_id}/images/order",
        headers=admin_headers,
        json={"imageIds": reversed_ids},
    )
    assert repeat.status_code == 200
    assert [img["id"] for img in repeat.json()] == reversed_ids
    assert [img["sortOrder"] for img in repeat.json()] == [1, 2, 3, 4]
    bad_reorder = client.put(
        f"/api/v1/admin/products/{product_id}/images/order",
        headers=admin_headers,
        json={"imageIds": reversed_ids[:-1]},
    )
    assert bad_reorder.status_code == 422
    assert bad_reorder.json()["field"] == "imageIds"
    dup_reorder = client.put(
        f"/api/v1/admin/products/{product_id}/images/order",
        headers=admin_headers,
        json={"imageIds": [reversed_ids[0], reversed_ids[0], *reversed_ids[2:]]},
    )
    assert dup_reorder.status_code == 422
    unchanged_order = [
        img["id"]
        for img in client.get(
            f"/api/v1/admin/products/{product_id}/images", headers=admin_headers
        ).json()
    ]
    assert unchanged_order == reversed_ids

    # 移除当前主图：只停用，不物理删除文件；自动选出新主图
    primary_id = next(
        img["id"]
        for img in client.get(
            f"/api/v1/admin/products/{product_id}/images", headers=admin_headers
        ).json()
        if img["isPrimary"]
    )
    primary_url = next(
        img["url"]
        for img in client.get(
            f"/api/v1/admin/products/{product_id}/images", headers=admin_headers
        ).json()
        if img["id"] == primary_id
    )
    removed = client.delete(
        f"/api/v1/admin/products/{product_id}/images/{primary_id}",
        headers=admin_headers,
    )
    assert removed.status_code == 200, removed.text
    removed_body = removed.json()
    assert primary_id not in [img["id"] for img in removed_body["images"]]
    assert sum(1 for img in removed_body["images"] if img["isPrimary"]) == 1
    assert removed_body["imageUrl"] != primary_url
    assert removed_body["imageUrl"].startswith("/media/products/")
    # 文件仍可访问
    still_served = client.get(primary_url)
    assert still_served.status_code == 200
    with SessionLocal() as session:
        row = session.get(ProductImage, primary_id)
        assert row is not None
        assert row.is_active is False
        assert row.is_primary is False


def test_order_image_snapshot_survives_primary_change_and_removal(client, guest, admin_headers):
    product_id = "p-berry"
    first = _post_image(
        client, admin_headers, product_id, filename="snap-a.png", fmt="PNG"
    )
    assert first.status_code == 201, first.text
    url_a = first.json()["url"]
    second = _post_image(
        client, admin_headers, product_id, filename="snap-b.png", fmt="PNG"
    )
    assert second.status_code == 201, second.text
    url_b = second.json()["url"]
    second_id = second.json()["id"]
    first_id = first.json()["id"]

    draft = pickup_draft(
        slot_id=PICKUP_SLOT,
        quantity=1,
        customizations={"candles": "classic"},
        client_request_id="img-snapshot-order-1",
    )
    quote_before = client.post("/api/v1/checkout/quote", json=draft).json()
    assert quote_before["lines"][0]["imageKey"] == "berry"
    assert quote_before["lines"][0]["imageUrl"] == url_a
    order_resp = create_order(client, guest, draft)
    assert order_resp.status_code == 201, order_resp.text
    order = order_resp.json()
    order_no = order["orderNo"]
    assert order["items"][0]["imageKey"] == "berry"
    assert order["items"][0]["imageUrl"] == url_a

    # 切换主图后：新 Quote 用新主图，旧订单仍用旧主图
    switched = client.patch(
        f"/api/v1/admin/products/{product_id}/images/{second_id}",
        headers=admin_headers,
        json={"isPrimary": True},
    )
    assert switched.status_code == 200
    quote_after_switch = client.post(
        "/api/v1/checkout/quote",
        json=pickup_draft(
            slot_id=PICKUP_SLOT, customizations={"candles": "classic"}, client_request_id=None
        ),
    ).json()
    assert quote_after_switch["lines"][0]["imageUrl"] == url_b
    old_after_switch = client.get(f"/api/v1/orders/{order_no}", headers=guest["headers"]).json()
    assert old_after_switch["items"][0]["imageUrl"] == url_a

    # 移除旧主图文件后，旧订单快照与图片 URL 仍然可访问
    delete_a = client.delete(
        f"/api/v1/admin/products/{product_id}/images/{first_id}", headers=admin_headers
    )
    assert delete_a.status_code == 200, delete_a.text
    assert first_id not in [img["id"] for img in delete_a.json()["images"]]
    assert client.get(url_a).status_code == 200
    old_after_delete = client.get(f"/api/v1/orders/{order_no}", headers=guest["headers"]).json()
    assert old_after_delete["items"][0]["imageUrl"] == url_a
    assert old_after_delete["items"][0]["imageKey"] == "berry"

    # 再移除剩余图片：商品无图，旧订单图片仍可访问，新订单无 imageUrl 但保留旧 imageKey
    delete_b = client.delete(
        f"/api/v1/admin/products/{product_id}/images/{second_id}", headers=admin_headers
    )
    assert delete_b.status_code == 200, delete_b.text
    assert delete_b.json()["images"] == []
    assert delete_b.json().get("imageUrl") is None
    assert client.get(url_a).status_code == 200
    assert client.get(url_b).status_code == 200
    old_after_all = client.get(f"/api/v1/orders/{order_no}", headers=guest["headers"]).json()
    assert old_after_all["items"][0]["imageUrl"] == url_a

    no_image_order = create_order(
        client,
        guest,
        pickup_draft(
            slot_id=PICKUP_SLOT_ALT,
            client_request_id="img-snapshot-order-2",
        ),
    )
    assert no_image_order.status_code == 201, no_image_order.text
    no_image_line = no_image_order.json()["items"][0]
    assert no_image_line["imageKey"] == "berry"
    assert no_image_line.get("imageUrl") is None

    # 数据库只存相对 URL 快照
    with SessionLocal() as session:
        from app.modules.orders.models import Order as OrderModel, OrderLine

        db_order = session.scalar(select(OrderModel).where(OrderModel.order_no == order_no))
        assert db_order is not None
        line = session.scalar(select(OrderLine).where(OrderLine.order_id == db_order.id))
        assert line is not None
        assert line.image_url == url_a
        assert line.image_url.startswith("/media/products/")
