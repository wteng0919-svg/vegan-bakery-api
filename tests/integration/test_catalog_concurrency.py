from __future__ import annotations

import threading
from io import BytesIO

from sqlalchemy import func, select
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.core.db import SessionLocal
from app.core.errors import AppError
from app.modules.admin.schemas import SkuCreateIn
from app.modules.catalog.admin_service import create_sku, upload_product_image
from app.modules.catalog.models import ProductImage, ProductSku
from app.modules.inventory_or_capacity.models import Inventory
from tests.helpers import make_image_bytes


def _run_concurrently(functions):
    barrier = threading.Barrier(len(functions))
    results: list[tuple] = []
    lock = threading.Lock()

    def runner(index: int, fn):
        try:
            barrier.wait(timeout=10)
            value = fn()
            with lock:
                results.append((index, "ok", value))
        except AppError as exc:
            with lock:
                results.append((index, "app_error", exc.code, exc.field))
        except Exception as exc:  # noqa: BLE001
            with lock:
                results.append((index, "exception", type(exc).__name__, str(exc)[:300]))

    threads = [threading.Thread(target=runner, args=(i, fn)) for i, fn in enumerate(functions)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert all(not thread.is_alive() for thread in threads)
    return results


def test_concurrent_duplicate_sku_code_leaves_single_sku_and_inventory(client):
    payload = SkuCreateIn(
        spec_label="并发测试规格",
        code="SY-RACE-INV-1",
        price_cents=1000,
        max_per_order=1,
        fulfillments=["pickup"],
        is_active=False,
        track_inventory=True,
        initial_stock=9,
    )

    def make_fn(product_id: str):
        def run():
            with SessionLocal() as session:
                created = create_sku(session, product_id, payload)
                return next(sku.id for sku in created.skus if sku.code == "SY-RACE-INV-1")

        return run

    results = _run_concurrently([make_fn("p-berry"), make_fn("p-forest")])
    ok = [r for r in results if r[1] == "ok"]
    errors = [r for r in results if r[1] == "app_error"]
    exceptions = [r for r in results if r[1] == "exception"]
    assert exceptions == [], results
    assert len(ok) == 1, results
    assert len(errors) == 1, results
    assert errors[0][2] == "CONFLICT"
    assert errors[0][3] == "code"

    with SessionLocal() as session:
        skus = list(
            session.scalars(select(ProductSku).where(ProductSku.code == "SY-RACE-INV-1")).all()
        )
        assert len(skus) == 1
        inventory_rows = list(
            session.scalars(select(Inventory).where(Inventory.sku_id == skus[0].id)).all()
        )
        assert len(inventory_rows) == 1
        assert inventory_rows[0].stock_quantity == 9
        assert inventory_rows[0].reserved_quantity == 0
        assert inventory_rows[0].sold_quantity == 0
        assert (
            session.scalar(
                select(func.count(ProductImage.id)).where(
                    ProductImage.product_id.in_(["p-berry", "p-forest"])
                )
            )
            == 0
        )


def test_concurrent_image_uploads_keep_single_primary_and_deterministic_order(client):
    image_bytes = make_image_bytes(fmt="PNG")

    def make_fn(index: int):
        def run():
            upload = StarletteUploadFile(
                file=BytesIO(image_bytes), filename=f"race-{index}.png"
            )
            with SessionLocal() as session:
                created = upload_product_image(
                    session,
                    "p-berry",
                    upload,
                    alt_text=f"并发图 {index}",
                )
                return created.id

        return run

    results = _run_concurrently([make_fn(1), make_fn(2)])
    assert all(r[1] == "ok" for r in results), results
    assert len({r[2] for r in results}) == 2

    with SessionLocal() as session:
        rows = list(
            session.scalars(
                select(ProductImage)
                .where(ProductImage.product_id == "p-berry", ProductImage.is_active.is_(True))
                .order_by(ProductImage.sort_order, ProductImage.id)
            ).all()
        )
        assert len(rows) == 2
        assert sum(1 for row in rows if row.is_primary) == 1
        assert sorted(row.sort_order for row in rows) == [1, 2]
        assert len({row.file_path for row in rows}) == 2
        first_order = [(row.id, row.sort_order, row.is_primary) for row in rows]

    # 重复读取顺序完全一致
    with SessionLocal() as session:
        rows = list(
            session.scalars(
                select(ProductImage)
                .where(ProductImage.product_id == "p-berry", ProductImage.is_active.is_(True))
                .order_by(ProductImage.sort_order, ProductImage.id)
            ).all()
        )
        assert [(row.id, row.sort_order, row.is_primary) for row in rows] == first_order


def test_sku_edit_track_inventory_code_and_status(client, admin_headers):
    created = client.post(
        "/api/v1/admin/products",
        headers=admin_headers,
        json={
            "name": "SKU 编辑测试",
            "slug": "sku-edit-test",
            "categoryId": "bakery",
            "description": "用于验证 SKU 编辑能力",
            "channels": ["express"],
            "skus": [
                {
                    "specLabel": "整条",
                    "code": "SY-EDIT-1",
                    "priceCents": 1000,
                    "maxPerOrder": 3,
                    "fulfillments": ["express"],
                    "isActive": True,
                    "trackInventory": False,
                }
            ],
        },
    )
    assert created.status_code == 201, created.text
    sku_id = created.json()["skus"][0]["id"]
    missing_inventory = client.get(
        f"/api/v1/admin/inventory/{sku_id}", headers=admin_headers
    )
    assert missing_inventory.status_code == 404

    enabled_inventory = client.patch(
        f"/api/v1/admin/skus/{sku_id}",
        headers=admin_headers,
        json={
            "code": "SY-EDIT-1-NEW",
            "specLabel": "整条 · 新规格",
            "priceCents": 1200,
            "maxPerOrder": 4,
            "sortOrder": 5,
            "trackInventory": True,
            "stockQuantity": 5,
        },
    )
    assert enabled_inventory.status_code == 200, enabled_inventory.text
    sku = enabled_inventory.json()["skus"][0]
    assert sku["id"] == sku_id
    assert sku["code"] == "SY-EDIT-1-NEW"
    assert sku["specLabel"] == "整条 · 新规格"
    assert sku["priceCents"] == 1200
    assert sku["maxPerOrder"] == 4
    assert sku["sortOrder"] == 5
    assert sku["trackInventory"] is True
    inventory = client.get(f"/api/v1/admin/inventory/{sku_id}", headers=admin_headers)
    assert inventory.status_code == 200
    assert inventory.json()["stockQuantity"] == 5

    adjusted = client.patch(
        f"/api/v1/admin/skus/{sku_id}",
        headers=admin_headers,
        json={"stockQuantity": 3},
    )
    assert adjusted.status_code == 200
    assert (
        client.get(f"/api/v1/admin/inventory/{sku_id}", headers=admin_headers).json()[
            "stockQuantity"
        ]
        == 3
    )
    negative_stock = client.patch(
        f"/api/v1/admin/skus/{sku_id}",
        headers=admin_headers,
        json={"stockQuantity": -1},
    )
    assert negative_stock.status_code == 422
    stock_without_tracking = client.patch(
        f"/api/v1/admin/skus/{sku_id}",
        headers=admin_headers,
        json={"trackInventory": False, "stockQuantity": 2},
    )
    assert stock_without_tracking.status_code == 422
    assert stock_without_tracking.json()["field"] == "stockQuantity"
    deactivate = client.patch(
        f"/api/v1/admin/skus/{sku_id}",
        headers=admin_headers,
        json={"isActive": False},
    )
    assert deactivate.status_code == 200
    assert deactivate.json()["skus"][0]["isActive"] is False
    # 已启用库存管理的 SKU 停用后库存记录仍保留
    assert (
        client.get(f"/api/v1/admin/inventory/{sku_id}", headers=admin_headers).status_code
        == 200
    )
