"""支付适配接口（本轮不接真实微信支付）。

- PaymentAdapter 定义统一下单 / 通知验签与解析 / 退款接口；
- MockPaymentAdapter 仅用于 development/test 的模拟支付；
- WeChatPayAdapter 为正式接入预留，目前统一抛出 PAYMENT_NOT_CONFIGURED；
- 生产环境（ENVIRONMENT=production）即使 PAYMENT_MODE=mock 也不会启用模拟支付。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from app.core.config import get_settings
from app.core.errors import AppError


@dataclass(frozen=True)
class PaymentIntent:
    provider: str
    out_trade_no: str
    amount_cents: int
    currency: str = "CNY"
    pay_params: dict[str, Any] | None = None


@dataclass(frozen=True)
class PaymentNotification:
    provider: str
    event_id: str
    order_no: str
    amount_cents: int
    provider_transaction_id: str
    succeeded: bool
    raw_payload: dict[str, Any]


class PaymentAdapter(ABC):
    name: str

    @abstractmethod
    def create_payment(self, *, order_no: str, amount_cents: int, description: str) -> PaymentIntent:
        """向支付渠道创建支付单并返回客户端拉起支付所需参数。"""

    @abstractmethod
    def parse_notification(self, headers: dict[str, str], body: bytes) -> PaymentNotification:
        """校验并解析支付渠道异步通知。"""

    @abstractmethod
    def refund(self, *, order_no: str, payment_no: str, amount_cents: int, reason: str) -> str:
        """发起退款并返回渠道退款单号。"""


class DisabledPaymentAdapter(PaymentAdapter):
    name = "disabled"

    def _unavailable(self) -> AppError:
        return AppError("FORBIDDEN", "真实支付通道尚未接入，当前环境不可用", field="payment")

    def create_payment(self, *, order_no: str, amount_cents: int, description: str) -> PaymentIntent:
        raise self._unavailable()

    def parse_notification(self, headers: dict[str, str], body: bytes) -> PaymentNotification:
        raise self._unavailable()

    def refund(self, *, order_no: str, payment_no: str, amount_cents: int, reason: str) -> str:
        raise self._unavailable()


class WeChatPayAdapter(DisabledPaymentAdapter):
    """预留微信支付实现：需要商户号、证书、APIv3 密钥与回调地址等凭据后再接入。"""

    name = "wechat"

    def _unavailable(self) -> AppError:
        return AppError("FORBIDDEN", "微信支付尚未接入（缺少商户凭据）", field="payment")


class MockPaymentAdapter(PaymentAdapter):
    """仅开发/测试使用的模拟支付适配器，不产生真实扣款。"""

    name = "mock"

    def __init__(self) -> None:
        if not get_settings().mock_payment_enabled:
            raise AppError("FORBIDDEN", "模拟支付在当前环境不可用", field="payment")

    def create_payment(self, *, order_no: str, amount_cents: int, description: str) -> PaymentIntent:
        return PaymentIntent(
            provider=self.name,
            out_trade_no=order_no,
            amount_cents=amount_cents,
            currency="CNY",
            pay_params={"simulated": True, "description": description},
        )

    def parse_notification(self, headers: dict[str, str], body: bytes) -> PaymentNotification:
        raise AppError("FORBIDDEN", "模拟支付不走外部异步通知", field="payment")

    def refund(self, *, order_no: str, payment_no: str, amount_cents: int, reason: str) -> str:
        return f"MOCK-REFUND-{payment_no}"


def get_payment_adapter(provider: str = "mock") -> PaymentAdapter:
    settings = get_settings()
    if provider == "mock":
        if settings.mock_payment_enabled:
            return MockPaymentAdapter()
        return DisabledPaymentAdapter()
    if provider == "wechat":
        return WeChatPayAdapter()
    return DisabledPaymentAdapter()
