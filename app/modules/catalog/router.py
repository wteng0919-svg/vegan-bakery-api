from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.modules.catalog import service
from app.modules.catalog.schemas import CategoryOut, ProductOut

router = APIRouter(tags=["catalog"])


@router.get(
    "/products",
    response_model=list[ProductOut],
    response_model_exclude_none=True,
    summary="商品列表（按销售通道与分类筛选）",
)
def list_products(
    channel: str = Query(..., description="local 或 express"),
    category: str = Query("all", description="all / cake / dessert / bakery"),
    db: Session = Depends(get_db),
) -> list[ProductOut]:
    return service.list_products(db, channel=channel, category=category)


@router.get(
    "/products/{slug}",
    response_model=ProductOut,
    response_model_exclude_none=True,
    summary="商品详情",
)
def get_product(slug: str, db: Session = Depends(get_db)) -> ProductOut:
    return service.get_product_by_slug(db, slug)


@router.get(
    "/categories",
    response_model=list[CategoryOut],
    response_model_exclude_none=True,
    summary="商品分类",
)
def list_categories(db: Session = Depends(get_db)) -> list[CategoryOut]:
    return service.list_categories(db)
