"""通知适配接口（短信 / 微信订阅消息本轮不接，保留接口供后续实现）。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class NotificationSender(ABC):
    @abstractmethod
    def send(self, *, channel: str, recipient: str, template: str, params: dict[str, Any] | None = None) -> None:
        """发送通知（短信 / 订阅消息等）。"""


class NullNotificationSender(NotificationSender):
    """开发环境空实现：不真正发送任何短信或外部通知。"""

    def send(self, *, channel: str, recipient: str, template: str, params: dict[str, Any] | None = None) -> None:
        return None


def get_notification_sender() -> NotificationSender:
    return NullNotificationSender()
