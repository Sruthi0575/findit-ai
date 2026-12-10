"""Automated notification engine supporting MongoDB history, deduplication, privacy redaction, FCM push, and WebSockets."""

from __future__ import annotations

import asyncio
import logging
import re
from collections import defaultdict
from typing import Any, Literal

from bson import ObjectId
from fastapi import WebSocket
from motor.motor_asyncio import AsyncIOMotorDatabase
from pymongo.errors import DuplicateKeyError

from app.db.repositories import parse_object_id
from app.models.documents import serialize_notification, utc_now_iso
from app.services.fcm_service import is_fcm_configured, send_push_notification

logger = logging.getLogger("findit.notifications")

NotificationType = Literal[
    "match_found",
    "verification_required",
    "claim_submitted",
    "claim_approved",
    "claim_rejected",
    "item_recovered",
    "admin_update",
    "report_created",
]

VALID_NOTIFICATION_TYPES: set[str] = {
    "match_found",
    "verification_required",
    "claim_submitted",
    "claim_approved",
    "claim_rejected",
    "item_recovered",
    "admin_update",
    "report_created",
}


class NotificationWebSocketHub:
    """In-process real-time WebSocket hub broadcasting per-user notification events."""

    def __init__(self) -> None:
        self._connections: dict[str, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def connect(self, user_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections[user_id].add(websocket)

    async def disconnect(self, user_id: str, websocket: WebSocket) -> None:
        async with self._lock:
            sockets = self._connections.get(user_id)
            if sockets and websocket in sockets:
                sockets.remove(websocket)
                if not sockets:
                    self._connections.pop(user_id, None)

    async def send_event(self, user_id: str, event: str, payload: dict[str, Any]) -> int:
        async with self._lock:
            targets = list(self._connections.get(user_id, set()))
        if not targets:
            return 0

        message = {"event": event, "payload": payload, "timestamp": utc_now_iso()}
        delivered = 0
        stale: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(message)
                delivered += 1
            except Exception:
                stale.append(ws)

        for ws in stale:
            await self.disconnect(user_id, ws)
        return delivered


ws_notification_hub = NotificationWebSocketHub()


def sanitize_notification_text(text: str, private_secrets: list[str] | None = None) -> str:
    """Ensure no confidential finder notes or private item clues ever leak into notification text."""
    cleaned = " ".join((text or "").strip().split())
    for secret in private_secrets or []:
        secret_clean = (secret or "").strip()
        if len(secret_clean) >= 4:
            cleaned = re.sub(re.escape(secret_clean), "[confidential detail redacted]", cleaned, flags=re.IGNORECASE)
    return cleaned[:280]


class NotificationService:
    """Authoritative notification service handling deduplication, MongoDB persistence, FCM push, and WS broadcast."""

    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self.db = db

    async def register_device_token(
        self,
        *,
        user_id: str,
        token: str,
        platform: str = "web",
        device_label: str = "Campus Browser",
    ) -> dict[str, Any]:
        clean_token = token.strip()
        user_oid = parse_object_id(user_id)
        now = utc_now_iso()

        await self.db.device_tokens.update_one(
            {"userId": user_oid, "token": clean_token},
            {
                "$set": {
                    "platform": platform[:20],
                    "deviceLabel": device_label.strip()[:80] or "Campus Browser",
                    "lastSeenAt": now,
                },
                "$setOnInsert": {
                    "userId": user_oid,
                    "token": clean_token,
                    "createdAt": now,
                },
            },
            upsert=True,
        )
        # Keep users.fcmTokens in sync for backwards compatibility
        await self.db.users.update_one({"_id": user_oid}, {"$addToSet": {"fcmTokens": clean_token}})
        return {
            "registered": True,
            "platform": platform[:20],
            "deviceLabel": device_label.strip()[:80] or "Campus Browser",
            "tokenSuffix": clean_token[-8:],
            "pushEnabled": is_fcm_configured(),
        }

    async def unregister_device_token(self, *, user_id: str, token: str) -> dict[str, bool]:
        clean_token = token.strip()
        user_oid = parse_object_id(user_id)
        await self.db.device_tokens.delete_one({"userId": user_oid, "token": clean_token})
        await self.db.users.update_one({"_id": user_oid}, {"$pull": {"fcmTokens": clean_token}})
        return {"unregistered": True}

    async def list_user_devices(self, user_id: str) -> list[dict[str, Any]]:
        user_oid = parse_object_id(user_id)
        docs = await self.db.device_tokens.find({"userId": user_oid}).sort("lastSeenAt", -1).to_list(length=20)
        return [
            {
                "id": str(d["_id"]),
                "platform": d.get("platform", "web"),
                "deviceLabel": d.get("deviceLabel", "Campus Browser"),
                "tokenSuffix": str(d.get("token", ""))[-8:],
                "lastSeenAt": d.get("lastSeenAt") or d.get("createdAt"),
            }
            for d in docs
        ]

    async def _collect_user_tokens(self, user_oid: ObjectId) -> list[str]:
        tokens: list[str] = []
        device_docs = await self.db.device_tokens.find({"userId": user_oid}, {"token": 1}).to_list(length=50)
        tokens.extend(str(d["token"]) for d in device_docs if d.get("token"))
        user_doc = await self.db.users.find_one({"_id": user_oid}, {"fcmTokens": 1})
        if user_doc and isinstance(user_doc.get("fcmTokens"), list):
            tokens.extend(str(t) for t in user_doc["fcmTokens"] if t)
        return list(dict.fromkeys(tokens))

    async def _prune_invalid_tokens(self, user_oid: ObjectId, invalid_tokens: list[str]) -> None:
        if not invalid_tokens:
            return
        await self.db.device_tokens.delete_many({"userId": user_oid, "token": {"$in": invalid_tokens}})
        await self.db.users.update_one({"_id": user_oid}, {"$pull": {"fcmTokens": {"$in": invalid_tokens}}})

    async def dispatch(
        self,
        *,
        user_id: str,
        notif_type: NotificationType,
        title: str,
        message: str,
        link: str,
        dedupe_key: str | None = None,
        private_secrets: list[str] | None = None,
    ) -> dict[str, Any]:
        """Persist a privacy-safe, deduplicated notification, push via FCM, and emit over WebSocket."""
        if notif_type not in VALID_NOTIFICATION_TYPES:
            raise ValueError(f"Unsupported notification type: {notif_type}")

        user_oid = parse_object_id(user_id)
        safe_title = sanitize_notification_text(title, private_secrets)[:140]
        safe_message = sanitize_notification_text(message, private_secrets)
        safe_link = link if link.startswith("/") else "/notifications"

        # Prevent duplicate notifications for the same (userId, dedupeKey)
        if dedupe_key:
            existing = await self.db.notifications.find_one({"userId": user_oid, "dedupeKey": dedupe_key})
            if existing:
                serialized_existing = serialize_notification(existing)
                serialized_existing["deduplicated"] = True
                return serialized_existing

        doc: dict[str, Any] = {
            "userId": user_oid,
            "type": notif_type,
            "title": safe_title,
            "message": safe_message,
            "link": safe_link,
            "isRead": False,
            "createdAt": utc_now_iso(),
        }
        if dedupe_key:
            doc["dedupeKey"] = dedupe_key

        try:
            inserted = await self.db.notifications.insert_one(doc)
            doc["_id"] = inserted.inserted_id
        except DuplicateKeyError:
            existing = await self.db.notifications.find_one({"userId": user_oid, "dedupeKey": dedupe_key})
            if existing:
                serialized_existing = serialize_notification(existing)
                serialized_existing["deduplicated"] = True
                return serialized_existing
            raise

        serialized = serialize_notification(doc)

        # 1. Push real-time in-app update over WebSocket
        unread_count = await self.db.notifications.count_documents(
            {"$or": [{"userId": user_oid}, {"userId": user_id}], "isRead": False}
        )
        await ws_notification_hub.send_event(
            user_id,
            "notification:created",
            {"notification": serialized, "unreadCount": unread_count},
        )

        # 2. Send Firebase Cloud Messaging push notification (non-fatal on error + prunes stale tokens)
        if is_fcm_configured():
            try:
                tokens = await self._collect_user_tokens(user_oid)
                if tokens:
                    push_result = await asyncio.to_thread(
                        send_push_notification,
                        tokens,
                        safe_title,
                        safe_message,
                        {
                            "notificationId": serialized["id"],
                            "type": notif_type,
                            "link": safe_link,
                        },
                    )
                    if push_result.get("invalidTokens"):
                        await self._prune_invalid_tokens(user_oid, push_result["invalidTokens"])
                    if push_result.get("errors"):
                        logger.warning(
                            "Partial FCM delivery error for user %s: %s", user_id, push_result["errors"]
                        )
            except Exception as exc:
                logger.warning("Non-fatal FCM push failure for user %s: %s", user_id, exc)

        return serialized

    # -----------------------------------------------------------------------
    # Typed Event Triggers for all 7 Required Campus Lost & Found Events
    # -----------------------------------------------------------------------

    async def notify_match_found(
        self,
        *,
        owner_user_id: str,
        match_id: str,
        lost_item_name: str,
        found_item_name: str,
        match_percentage: int,
        private_secrets: list[str] | None = None,
    ) -> dict[str, Any]:
        return await self.dispatch(
            user_id=owner_user_id,
            notif_type="match_found",
            title=f"New Potential Match Found ({match_percentage}%)",
            message=(
                f'A possible match was detected for "{lost_item_name}" against found item "{found_item_name}". '
                "Review the candidate match and start ownership verification."
            ),
            link=f"/verify/{match_id}",
            dedupe_key=f"match_found:{match_id}",
            private_secrets=private_secrets,
        )

    async def notify_verification_required(
        self,
        *,
        claimant_user_id: str,
        claim_id: str,
        claim_code: str,
        match_id: str,
        item_name: str,
        private_secrets: list[str] | None = None,
    ) -> dict[str, Any]:
        return await self.dispatch(
            user_id=claimant_user_id,
            notif_type="verification_required",
            title=f"Ownership Verification Required ({claim_code})",
            message=f'Answer the verification questions for "{item_name}" so a campus administrator can review your claim.',
            link=f"/verify/{match_id}",
            dedupe_key=f"verification_required:{claim_id}",
            private_secrets=private_secrets,
        )

    async def notify_claim_submitted(
        self,
        *,
        claimant_user_id: str,
        claimant_name: str,
        claim_id: str,
        claim_code: str,
        item_name: str,
        ai_confidence: int | None = None,
        private_secrets: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        results.append(
            await self.dispatch(
                user_id=claimant_user_id,
                notif_type="claim_submitted",
                title=f"Ownership Claim Submitted ({claim_code})",
                message=f'Your ownership claim for "{item_name}" has been received and is awaiting administrator review.',
                link="/my-reports",
                dedupe_key=f"claim_submitted:claimant:{claim_id}",
                private_secrets=private_secrets,
            )
        )
        admins = await self.db.users.find({"role": "admin"}, {"_id": 1}).to_list(length=50)
        for admin in admins:
            admin_id = str(admin["_id"])
            conf_note = f" (advisory alignment: {ai_confidence}%)" if ai_confidence is not None else ""
            results.append(
                await self.dispatch(
                    user_id=admin_id,
                    notif_type="claim_submitted",
                    title=f"Ownership Claim Ready for Review ({claim_code})",
                    message=f'{claimant_name} submitted an ownership claim for "{item_name}"{conf_note}.',
                    link="/admin",
                    dedupe_key=f"claim_submitted:admin:{claim_id}:{admin_id}",
                    private_secrets=private_secrets,
                )
            )
        return results

    async def notify_claim_decision(
        self,
        *,
        claimant_user_id: str,
        claim_id: str,
        claim_code: str,
        decision: Literal["approved", "rejected"],
        item_name: str,
        dropoff_location: str = "Campus Security Desk",
        admin_note: str | None = None,
        private_secrets: list[str] | None = None,
    ) -> dict[str, Any]:
        is_approved = decision == "approved"
        note_suffix = f" Note: {admin_note.strip()}" if admin_note and admin_note.strip() else ""
        return await self.dispatch(
            user_id=claimant_user_id,
            notif_type="claim_approved" if is_approved else "claim_rejected",
            title=f"Claim Approved ({claim_code})" if is_approved else f"Claim Rejected ({claim_code})",
            message=(
                f'Your ownership claim for "{item_name}" was approved. Bring your campus ID to {dropoff_location} for pickup.{note_suffix}'
                if is_approved
                else f'Your ownership claim for "{item_name}" was not approved by campus administration.{note_suffix}'
            ),
            link="/my-reports",
            dedupe_key=f"claim_decision:{decision}:{claim_id}",
            private_secrets=private_secrets,
        )

    async def notify_item_recovered(
        self,
        *,
        user_id: str,
        item_id: str,
        item_name: str,
        recovery_code: str,
        handover_location: str = "Campus Security Desk",
        private_secrets: list[str] | None = None,
    ) -> dict[str, Any]:
        return await self.dispatch(
            user_id=user_id,
            notif_type="item_recovered",
            title=f"Item Marked as Recovered ({recovery_code})",
            message=f'"{item_name}" has been marked as recovered via {handover_location}.',
            link="/my-reports",
            dedupe_key=f"item_recovered:{item_id}",
            private_secrets=private_secrets,
        )

    async def notify_admin_update(
        self,
        *,
        admin_name: str,
        title: str,
        message: str,
        target_user_id: str | None = None,
        link: str = "/notifications",
        announcement_id: str | None = None,
    ) -> list[dict[str, Any]]:
        if target_user_id:
            return [
                await self.dispatch(
                    user_id=target_user_id,
                    notif_type="admin_update",
                    title=title,
                    message=f"{message} — {admin_name}",
                    link=link,
                    dedupe_key=f"admin_update:{announcement_id}:{target_user_id}" if announcement_id else None,
                )
            ]

        recipients = await self.db.users.find({"role": "student"}, {"_id": 1}).to_list(length=500)
        sent: list[dict[str, Any]] = []
        for user in recipients:
            uid = str(user["_id"])
            sent.append(
                await self.dispatch(
                    user_id=uid,
                    notif_type="admin_update",
                    title=title,
                    message=f"{message} — {admin_name}",
                    link=link,
                    dedupe_key=f"admin_update:{announcement_id}:{uid}" if announcement_id else None,
                )
            )
        return sent
