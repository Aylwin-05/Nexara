import logging
from typing import Any
from uuid import UUID

from app.websocket.connection_manager import manager

logger = logging.getLogger("app.websocket.events")


async def notify_user(
    user_id: UUID,
    event: str,
    payload: dict[str, Any] | None = None,
) -> None:
    """Send an event to one user across all their devices."""
    message: dict[str, Any] = {"event": event}
    if payload:
        message.update(payload)
    await manager.send_to_user(user_id, message)


async def notify_users(
    user_ids: list[UUID],
    event: str,
    payload: dict[str, Any] | None = None,
) -> None:
    """Send an event to multiple users."""
    for uid in user_ids:
        await notify_user(uid, event, payload)


async def notify_conversation(
    conversation_id: UUID,
    event: str,
    payload: dict[str, Any] | None = None,
    exclude_user_ids: set[UUID] | None = None,
) -> None:
    """Broadcast an event to all conversation participants."""
    message: dict[str, Any] = {"event": event}
    if payload:
        message.update(payload)
    await manager.broadcast(conversation_id, message, exclude_user_ids=exclude_user_ids)


async def safe_member_ids(conversation_id: UUID, user_id: UUID | None = None) -> list[str]:
    """Resolve participant UUIDs safely, returning string IDs."""
    result = await manager._member_ids(conversation_id, user_id=None)
    return [str(r) for r in result]


async def broadcast_raw(
    conversation_id: UUID,
    raw_event: dict[str, Any],
    exclude_user_ids: set[UUID] | None = None,
) -> None:
    """Broadcast a raw event dict to conversation members."""
    await manager.broadcast(conversation_id, raw_event, exclude_user_ids=exclude_user_ids)


async def notify_group_avatar_changed(
    conversation_id: UUID,
    avatar_url: str,
    changed_by: UUID,
) -> None:
    """Broadcast group avatar change with a ready-to-consume payload."""
    await notify_conversation(
        conversation_id,
        "group_avatar_changed",
        {
            "conversation_id": str(conversation_id),
            "avatar_url": avatar_url,
            "changed_by": str(changed_by),
        },
    )


async def notify_conversations_changed() -> None:
    """Broadcast a conversations_changed signal so the sidebar refreshes."""
    await notify_conversation(
        None,
        "conversations_changed",
        {},
        exclude_user_ids=None,
    )
