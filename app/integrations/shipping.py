"""物流查询适配接口（本轮不接真实地图/物流接口，预留由运营手动录入物流单号）。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class TrackingSnapshot:
    carrier: str
    tracking_no: str
    status: str
    events: list[dict[str, str]]


class ShippingProvider(ABC):
    @abstractmethod
    def query_tracking(self, *, carrier: str, tracking_no: str) -> TrackingSnapshot:
        """按承运商与单号查询物流轨迹。"""


class ManualShippingProvider(ShippingProvider):
    """默认实现：物流信息由管理员在后台手动录入，不调用外部接口。"""

    def query_tracking(self, *, carrier: str, tracking_no: str) -> TrackingSnapshot:
        return TrackingSnapshot(carrier=carrier, tracking_no=tracking_no, status="unknown", events=[])


def get_shipping_provider() -> ShippingProvider:
    return ManualShippingProvider()
