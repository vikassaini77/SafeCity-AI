"""Multi-channel notification service."""

from app.services.notifications.dispatcher import (
    NotificationDispatcher,
    NotificationPolicy,
    notification_dispatcher,
)

__all__ = ["NotificationDispatcher", "NotificationPolicy", "notification_dispatcher"]
