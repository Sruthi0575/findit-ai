"""Notifications REST & WebSocket router for in-app alerts, FCM device tokens, and admin announcements."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, Field

from app.core.security import decode_access_token, get_current_user, require_admin
from app.db.mongodb import get_database
from app.db.repositories import NotificationRepository, parse_object_id
from app.models.documents import serialize_notification
from app.services.fcm_service import is_fcm_configured
from app.services.notification_service import (
    VALID_NOTIFICATION_TYPES,
    NotificationService,
    ws_notification_hub,
)

router = APIRouter(prefix="/notifications", tags=["Notifications"])


class DeviceTokenPayload(BaseModel):
    token: str = Field(..., min_length=20, max_length=512, description="FCM registration token for the current device.")
    platform: Literal["web", "android", "ios"] = Field(default="web")
    deviceLabel: str = Field(default="Campus Browser", max_length=80)


class UnregisterTokenPayload(BaseModel):
    token: str = Field(..., min_length=20, max_length=512)


class AdminUpdateRequest(BaseModel):
    title: str = Field(..., min_length=3, max_length=120)
    message: str = Field(..., min_length=5, max_length=280)
    targetUserId: str | None = Field(default=None, description="Optional student userId; omit to broadcast to all students.")
    link: str = Field(default="/notifications", max_length=120)


@router.get("")
async def list_notifications(
    unread_only: bool = Query(default=False),
    notif_type: str | None = Query(default=None, alias="type"),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    db = get_database()
    repo = NotificationRepository(db)
    items = await repo.list_for_user(current_user["id"])
    unread_count = sum(1 for n in items if not n["isRead"])

    if unread_only:
        items = [n for n in items if not n["isRead"]]
    if notif_type and notif_type in VALID_NOTIFICATION_TYPES:
        items = [n for n in items if n["type"] == notif_type]

    return {
        "notifications": items,
        "unreadCount": unread_count,
        "pushEnabled": is_fcm_configured(),
    }


@router.get("/devices")
async def list_registered_devices(
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    service = NotificationService(get_database())
    devices = await service.list_user_devices(current_user["id"])
    return {"devices": devices, "pushEnabled": is_fcm_configured()}


@router.post("/device-token")
async def register_device_token(
    payload: DeviceTokenPayload,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Register or refresh an FCM push token for the authenticated user's browser or mobile device."""
    service = NotificationService(get_database())
    return await service.register_device_token(
        user_id=current_user["id"],
        token=payload.token,
        platform=payload.platform,
        device_label=payload.deviceLabel,
    )


@router.delete("/device-token")
async def unregister_device_token(
    payload: UnregisterTokenPayload,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, bool]:
    """Remove an FCM push token when the user logs out or disables browser notifications."""
    service = NotificationService(get_database())
    return await service.unregister_device_token(user_id=current_user["id"], token=payload.token)


@router.post("/admin-update", status_code=status.HTTP_201_CREATED)
async def send_admin_update(
    payload: AdminUpdateRequest,
    admin_user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Admin-only endpoint to dispatch an official campus Lost & Found update (in-app + WebSocket + FCM)."""
    if payload.targetUserId and not ObjectId.is_valid(payload.targetUserId):
        raise HTTPException(status_code=400, detail="Invalid targetUserId.")

    service = NotificationService(get_database())
    sent = await service.notify_admin_update(
        admin_name=admin_user["fullName"],
        title=payload.title.strip(),
        message=payload.message.strip(),
        target_user_id=payload.targetUserId,
        link=payload.link.strip() or "/notifications",
        announcement_id=uuid.uuid4().hex[:12],
    )
    return {"sentCount": len(sent), "notifications": sent[:10]}


@router.patch("/read-all")
async def mark_all_read(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    db = get_database()
    user_oid = parse_object_id(current_user["id"])
    await db.notifications.update_many(
        {"$or": [{"userId": user_oid}, {"userId": current_user["id"]}], "isRead": False},
        {"$set": {"isRead": True}},
    )
    await ws_notification_hub.send_event(current_user["id"], "notification:read_all", {"unreadCount": 0})
    return {"message": "All notifications marked as read.", "unreadCount": 0}


@router.patch("/{notification_id}/read")
async def mark_notification_read(
    notification_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if not ObjectId.is_valid(notification_id):
        raise HTTPException(status_code=400, detail="Invalid notification ID.")
    db = get_database()
    user_oid = parse_object_id(current_user["id"])
    updated = await db.notifications.find_one_and_update(
        {
            "_id": ObjectId(notification_id),
            "$or": [{"userId": user_oid}, {"userId": current_user["id"]}],
        },
        {"$set": {"isRead": True}},
        return_document=True,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Notification not found.")

    unread_count = await db.notifications.count_documents(
        {"$or": [{"userId": user_oid}, {"userId": current_user["id"]}], "isRead": False}
    )
    serialized = serialize_notification(updated)
    await ws_notification_hub.send_event(
        current_user["id"],
        "notification:read",
        {"notificationId": serialized["id"], "unreadCount": unread_count},
    )
    return {"notification": serialized, "unreadCount": unread_count}


@router.websocket("/ws")
async def notifications_websocket(websocket: WebSocket) -> None:
    """Real-time authenticated WebSocket stream for live notification delivery."""
    token = websocket.query_params.get("token", "").strip()
    if not token:
        auth_header = websocket.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            token = auth_header.split(" ", 1)[1].strip()

    if not token:
        await websocket.close(code=4401, reason="Authentication token required.")
        return

    try:
        payload = decode_access_token(token)
        user_id = str(payload.get("sub") or "")
        jti = str(payload.get("jti") or "")
        if not user_id or not ObjectId.is_valid(user_id):
            await websocket.close(code=4401, reason="Invalid token subject.")
            return
        db = get_database()
        if jti and await db.revoked_tokens.find_one({"jti": jti}):
            await websocket.close(code=4401, reason="Token has been revoked.")
            return
    except Exception:
        await websocket.close(code=4401, reason="Invalid or expired token.")
        return

    await ws_notification_hub.connect(user_id, websocket)
    try:
        # Send authoritative initial unread count & recent notifications upon connect
        repo = NotificationRepository(db)
        recent = await repo.list_for_user(user_id, limit=25)
        await websocket.send_json(
            {
                "event": "notification:sync",
                "payload": {
                    "notifications": recent,
                    "unreadCount": sum(1 for n in recent if not n["isRead"]),
                },
            }
        )
        while True:
            client_msg = await websocket.receive_text()
            if client_msg.strip().lower() == "ping":
                await websocket.send_json({"event": "pong"})
    except WebSocketDisconnect:
        await ws_notification_hub.disconnect(user_id, websocket)
    except Exception:
        await ws_notification_hub.disconnect(user_id, websocket)
