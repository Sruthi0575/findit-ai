"""Typed async CRUD repositories for all 6 MongoDB collections using ObjectId relationships."""

import asyncio
import logging
import re
import secrets
from typing import Any

from bson import ObjectId
from motor.motor_asyncio import AsyncIOMotorDatabase
from pymongo import ReturnDocument

from app.models.documents import (
    serialize_claim,
    serialize_item,
    serialize_match,
    serialize_notification,
    serialize_user,
    utc_now_iso,
)
from app.services.fcm_service import is_fcm_configured, send_push_notification

logger = logging.getLogger("findit.repositories")


def parse_object_id(raw_id: str | ObjectId) -> ObjectId:
    if isinstance(raw_id, ObjectId):
        return raw_id
    if not isinstance(raw_id, str) or not ObjectId.is_valid(raw_id):
        raise ValueError(f"Invalid ObjectId: {raw_id!r}")
    return ObjectId(raw_id)


def serialize_recovery_record(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(doc["_id"]),
        "recoveryCode": doc["recoveryCode"],
        "itemId": str(doc["itemId"]),
        "claimId": str(doc["claimId"]) if doc.get("claimId") else None,
        "verifiedOwnerId": str(doc["verifiedOwnerId"]),
        "adminId": str(doc["adminId"]),
        "handoverStatus": doc["handoverStatus"],
        "handoverLocation": doc.get("handoverLocation", "Campus Security Desk"),
        "notes": doc.get("notes"),
        "recoveryTimestamp": doc["recoveryTimestamp"],
        "updatedAt": doc.get("updatedAt", doc["recoveryTimestamp"]),
        "item": doc.get("item"),
        "verifiedOwner": doc.get("verifiedOwner"),
        "admin": doc.get("admin"),
    }


class UserRepository:
    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self.collection = db.users

    async def create(self, doc: dict[str, Any]) -> dict[str, Any]:
        result = await self.collection.insert_one(doc)
        doc["_id"] = result.inserted_id
        return serialize_user(doc)

    async def find_by_id(self, user_id: str) -> dict[str, Any] | None:
        doc = await self.collection.find_one({"_id": parse_object_id(user_id)})
        return serialize_user(doc) if doc else None

    async def find_raw_by_email(self, email: str) -> dict[str, Any] | None:
        return await self.collection.find_one({"email": email.strip().lower()})

    async def update_profile(
        self, user_id: str, full_name: str, campus_id: str, department: str, phone: str
    ) -> dict[str, Any] | None:
        updated = await self.collection.find_one_and_update(
            {"_id": parse_object_id(user_id)},
            {
                "$set": {
                    "fullName": full_name.strip(),
                    "campusId": campus_id.strip(),
                    "department": department.strip(),
                    "phone": phone.strip(),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return serialize_user(updated) if updated else None

    async def count_admins(self) -> int:
        return await self.collection.count_documents({"role": "admin"})


class ItemRepository:
    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self.db = db
        self.collection = db.items

    async def create(
        self,
        *,
        user_id: str,
        reporter_name: str,
        reporter_email: str,
        item_type: str,
        item_name: str,
        description: str,
        category: str,
        location: str,
        date: str,
        time: str,
        dropoff_location: str | None = None,
        hidden_detail: str | None = None,
        image_url: str | None = None,
        image_mime_type: str | None = None,
        visual_intelligence: dict[str, Any] | None = None,
        image_recognition_features: dict[str, Any] | None = None,
        image_embedding: list[float] | None = None,
        text_embedding: list[float] | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        prefix = "LST" if item_type == "lost" else "FND"
        doc: dict[str, Any] = {
            "reportCode": f"{prefix}-{secrets.randbelow(89999) + 10000}",
            "userId": parse_object_id(user_id),
            "reportedBy": user_id,
            "reporterName": reporter_name,
            "reporterEmail": reporter_email,
            "type": item_type,
            "itemName": item_name.strip()[:140],
            "description": description.strip()[:1500],
            "category": category,
            "imageUrl": image_url,
            "imageMimeType": image_mime_type,
            "visualIntelligence": visual_intelligence,
            "imageRecognitionFeatures": image_recognition_features,
            "imageEmbedding": image_embedding,
            "textEmbedding": text_embedding,
            "location": location.strip()[:160],
            "dropoffLocation": dropoff_location,
            "date": date,
            "time": time,
            "hiddenDetail": hidden_detail,
            "status": "open",
            "createdAt": now,
            "updatedAt": now,
        }
        inserted = await self.collection.insert_one(doc)
        doc["_id"] = inserted.inserted_id
        return doc

    async def search(
        self,
        *,
        viewer_id: str,
        viewer_role: str,
        item_type: str = "all",
        category: str = "all",
        status_filter: str = "all",
        search: str = "",
        sort: str = "newest",
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {}
        if item_type in ("lost", "found"):
            query["type"] = item_type
        if category and category != "all":
            query["category"] = category
        if status_filter in ("open", "matched", "claim_pending", "recovered"):
            query["status"] = status_filter
        if search.strip():
            escaped = re.escape(search.strip()[:120])
            query["$or"] = [
                {"itemName": {"$regex": escaped, "$options": "i"}},
                {"description": {"$regex": escaped, "$options": "i"}},
                {"location": {"$regex": escaped, "$options": "i"}},
                {"reportCode": {"$regex": escaped, "$options": "i"}},
            ]

        sort_spec = [("createdAt", -1)]
        if sort == "oldest":
            sort_spec = [("createdAt", 1)]
        elif sort == "name":
            sort_spec = [("itemName", 1)]

        # Exclude large embedding vectors from general list payloads
        projection = {"imageEmbedding": 0, "textEmbedding": 0}
        docs = await self.collection.find(query, projection).sort(sort_spec).to_list(length=limit)
        return [serialize_item(d, viewer_id, viewer_role) for d in docs]

    async def update_status(self, item_id: str, new_status: str) -> dict[str, Any] | None:
        return await self.collection.find_one_and_update(
            {"_id": parse_object_id(item_id)},
            {"$set": {"status": new_status, "updatedAt": utc_now_iso()}},
            return_document=ReturnDocument.AFTER,
        )

    async def delete_with_cascade(self, item_id: str) -> bool:
        oid = parse_object_id(item_id)
        result = await self.collection.delete_one({"_id": oid})
        if result.deleted_count == 0:
            return False
        await self.db.matches.delete_many(
            {"$or": [{"lostItemId": oid}, {"foundItemId": oid}, {"lostItemId": item_id}, {"foundItemId": item_id}]}
        )
        await self.db.claims.delete_many(
            {"$or": [{"lostItemId": oid}, {"foundItemId": oid}, {"lostItemId": item_id}, {"foundItemId": item_id}]}
        )
        return True


class MatchRepository:
    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self.collection = db.matches

    async def upsert_match(
        self,
        *,
        lost_item_id: str,
        found_item_id: str,
        image_similarity_score: float,
        text_similarity_score: float,
        location_score: float,
        date_similarity_score: float,
        overall_match_score: float,
        matched_attributes: list[str],
        agent_reasoning: str,
    ) -> dict[str, Any]:
        """Atomically insert or update a match pair without creating duplicate records."""
        lost_oid = parse_object_id(lost_item_id)
        found_oid = parse_object_id(found_item_id)
        visual_score = round((image_similarity_score + text_similarity_score) / 2)
        context_score = round((location_score + date_similarity_score) / 2)
        overall_int = round(overall_match_score)

        doc = await self.collection.find_one_and_update(
            {"lostItemId": lost_oid, "foundItemId": found_oid},
            {
                "$set": {
                    "imageSimilarityScore": round(image_similarity_score, 2),
                    "textSimilarityScore": round(text_similarity_score, 2),
                    "locationScore": round(location_score, 2),
                    "dateSimilarityScore": round(date_similarity_score, 2),
                    "overallMatchScore": overall_int,
                    "matchPercentage": overall_int,
                    "visualScore": visual_score,
                    "contextScore": context_score,
                    "matchedAttributes": matched_attributes[:4],
                    "agentReasoning": agent_reasoning,
                },
                "$setOnInsert": {
                    "lostItemId": lost_oid,
                    "foundItemId": found_oid,
                    "status": "suggested",
                    "createdAt": utc_now_iso(),
                },
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return serialize_match(doc)


class ClaimRepository:
    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self.collection = db.claims

    async def create(
        self,
        *,
        user_id: str,
        claimant_name: str,
        claimant_email: str,
        match_id: str,
        lost_item_id: str,
        found_item_id: str,
        questions: list[dict[str, str]],
    ) -> dict[str, Any]:
        now = utc_now_iso()
        doc: dict[str, Any] = {
            "claimCode": f"CLM-{secrets.randbelow(89999) + 10000}",
            "userId": parse_object_id(user_id),
            "claimantId": user_id,
            "claimantName": claimant_name,
            "claimantEmail": claimant_email,
            "matchId": parse_object_id(match_id),
            "lostItemId": parse_object_id(lost_item_id),
            "foundItemId": parse_object_id(found_item_id),
            "questions": questions,
            "aiConfidence": None,
            "aiAssessment": None,
            "verificationStatus": "pending_answers",
            "adminReviewStatus": "pending",
            "status": "awaiting_answers",
            "adminNote": None,
            "reviewedBy": None,
            "reviewedAt": None,
            "createdAt": now,
            "updatedAt": now,
        }
        inserted = await self.collection.insert_one(doc)
        doc["_id"] = inserted.inserted_id
        return serialize_claim(doc)

    async def record_admin_decision(
        self, *, claim_id: str, decision: str, admin_name: str, admin_note: str | None
    ) -> dict[str, Any] | None:
        now = utc_now_iso()
        updated = await self.collection.find_one_and_update(
            {"_id": parse_object_id(claim_id)},
            {
                "$set": {
                    "status": decision,
                    "adminReviewStatus": decision,
                    "verificationStatus": "verified" if decision == "approved" else "failed",
                    "adminNote": admin_note,
                    "reviewedBy": admin_name,
                    "reviewedAt": now,
                    "updatedAt": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return serialize_claim(updated) if updated else None


class NotificationRepository:
    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self.db = db
        self.collection = db.notifications

    async def create(
        self, *, user_id: str, notif_type: str, title: str, message: str, link: str
    ) -> dict[str, Any]:
        user_oid = parse_object_id(user_id)
        doc: dict[str, Any] = {
            "userId": user_oid,
            "type": notif_type,
            "title": title,
            "message": message,
            "link": link,
            "isRead": False,
            "createdAt": utc_now_iso(),
        }
        inserted = await self.collection.insert_one(doc)
        doc["_id"] = inserted.inserted_id

        if is_fcm_configured():
            try:
                user_doc = await self.db.users.find_one({"_id": user_oid}, {"fcmTokens": 1})
                tokens = (user_doc or {}).get("fcmTokens") or []
                if tokens:
                    await asyncio.to_thread(
                        send_push_notification,
                        tokens,
                        title,
                        message,
                        {"type": notif_type, "link": link},
                    )
            except Exception as exc:
                logger.warning("Non-fatal FCM push dispatch failure for user %s: %s", user_id, exc)

        return serialize_notification(doc)

    async def list_for_user(self, user_id: str, limit: int = 100) -> list[dict[str, Any]]:
        oid = parse_object_id(user_id)
        docs = (
            await self.collection.find({"$or": [{"userId": oid}, {"userId": user_id}]})
            .sort("createdAt", -1)
            .to_list(length=limit)
        )
        return [serialize_notification(d) for d in docs]


class RecoveryRecordRepository:
    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self.db = db
        self.collection = db.recovery_records

    async def create_or_get(
        self,
        *,
        item_id: str,
        verified_owner_id: str,
        admin_id: str,
        claim_id: str | None = None,
        handover_status: str = "ready_for_pickup",
        handover_location: str = "Campus Security Desk",
        notes: str | None = None,
    ) -> dict[str, Any]:
        item_oid = parse_object_id(item_id)
        owner_oid = parse_object_id(verified_owner_id)
        admin_oid = parse_object_id(admin_id)
        claim_oid = parse_object_id(claim_id) if claim_id else None
        now = utc_now_iso()

        doc = await self.collection.find_one_and_update(
            {"itemId": item_oid},
            {
                "$set": {
                    "handoverStatus": handover_status,
                    "handoverLocation": handover_location,
                    "notes": notes,
                    "updatedAt": now,
                },
                "$setOnInsert": {
                    "recoveryCode": f"REC-{secrets.randbelow(89999) + 10000}",
                    "itemId": item_oid,
                    "claimId": claim_oid,
                    "verifiedOwnerId": owner_oid,
                    "adminId": admin_oid,
                    "recoveryTimestamp": now,
                },
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return serialize_recovery_record(doc)

    async def update_handover_status(
        self, recovery_id: str, handover_status: str, notes: str | None = None
    ) -> dict[str, Any] | None:
        update_fields: dict[str, Any] = {
            "handoverStatus": handover_status,
            "updatedAt": utc_now_iso(),
        }
        if notes is not None:
            update_fields["notes"] = notes
        updated = await self.collection.find_one_and_update(
            {"_id": parse_object_id(recovery_id)},
            {"$set": update_fields},
            return_document=ReturnDocument.AFTER,
        )
        return serialize_recovery_record(updated) if updated else None

    async def list_enriched(self, limit: int = 200) -> list[dict[str, Any]]:
        """Aggregate recovery records joined with item, verified owner, and admin via ObjectIds."""
        pipeline: list[dict[str, Any]] = [
            {"$sort": {"recoveryTimestamp": -1}},
            {"$limit": limit},
            {
                "$lookup": {
                    "from": "items",
                    "localField": "itemId",
                    "foreignField": "_id",
                    "as": "itemDocs",
                }
            },
            {
                "$lookup": {
                    "from": "users",
                    "localField": "verifiedOwnerId",
                    "foreignField": "_id",
                    "as": "ownerDocs",
                }
            },
            {
                "$lookup": {
                    "from": "users",
                    "localField": "adminId",
                    "foreignField": "_id",
                    "as": "adminDocs",
                }
            },
        ]
        docs = await self.collection.aggregate(pipeline).to_list(length=limit)
        results: list[dict[str, Any]] = []
        for doc in docs:
            item_doc = doc["itemDocs"][0] if doc.get("itemDocs") else None
            owner_doc = doc["ownerDocs"][0] if doc.get("ownerDocs") else None
            admin_doc = doc["adminDocs"][0] if doc.get("adminDocs") else None
            doc["item"] = (
                {
                    "id": str(item_doc["_id"]),
                    "reportCode": item_doc["reportCode"],
                    "itemName": item_doc["itemName"],
                    "category": item_doc["category"],
                    "location": item_doc["location"],
                }
                if item_doc
                else None
            )
            doc["verifiedOwner"] = serialize_user(owner_doc) if owner_doc else None
            doc["admin"] = serialize_user(admin_doc) if admin_doc else None
            results.append(serialize_recovery_record(doc))
        return results
