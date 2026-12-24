from __future__ import annotations

from fastapi import APIRouter

from app.api import health
from app.modules.admin.router import router as admin_router
from app.modules.catalog.router import router as catalog_router
from app.modules.checkout.router import router as checkout_router
from app.modules.customers.router import router as auth_router
from app.modules.inventory_or_capacity.router import router as availability_router
from app.modules.orders.router import router as orders_router

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(catalog_router)
api_router.include_router(availability_router)
api_router.include_router(checkout_router)
api_router.include_router(auth_router)
api_router.include_router(orders_router)
api_router.include_router(admin_router)
