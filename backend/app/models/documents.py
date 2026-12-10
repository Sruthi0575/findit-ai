from datetime import datetime, timezone
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def serialize_user(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(doc["_id"]),
        "fullName": doc["fullName"],
        "email": doc["email"],
        "role": doc["role"],
        "campusId": doc.get("campusId", ""),
        "department": doc.get("department", ""),
        "phone": doc.get("phone", ""),
        "createdAt": doc["createdAt"],
    }


def serialize_item(
    doc: dict[str, Any],
    viewer_id: str | None = None,
    viewer_role: str | None = None,
) -> dict[str, Any]:
    owner_id = str(doc.get("userId") or doc.get("reportedBy") or "")
    is_privileged = viewer_role == "admin" or (viewer_id is not None and owner_id == viewer_id)
    serialized: dict[str, Any] = {
        "id": str(doc["_id"]),
        "reportCode": doc["reportCode"],
        "type": doc["type"],
        "itemName": doc["itemName"],
        "description": doc["description"],
        "category": doc["category"],
        "date": doc["date"],
        "time": doc["time"],
        "location": doc["location"],
        "dropoffLocation": doc.get("dropoffLocation"),
        "imageUrl": doc.get("imageUrl"),
        "imageMimeType": doc.get("imageMimeType"),
        "status": doc["status"],
        "reportedBy": owner_id,
        "reporterName": doc["reporterName"],
        "reporterEmail": doc["reporterEmail"],
        "visualIntelligence": doc.get("visualIntelligence"),
        "imageRecognitionFeatures": doc.get("imageRecognitionFeatures"),
        "createdAt": doc["createdAt"],
        "updatedAt": doc["updatedAt"],
    }
    # Protect private ownership clue from non-owners and non-admins
    if is_privileged and doc.get("hiddenDetail"):
        serialized["hiddenDetail"] = doc["hiddenDetail"]
    return serialized


def serialize_match(doc: dict[str, Any]) -> dict[str, Any]:
    overall = doc.get("overallMatchScore", doc.get("matchPercentage", 0))
    return {
        "id": str(doc["_id"]),
        "lostItemId": str(doc["lostItemId"]),
        "foundItemId": str(doc["foundItemId"]),
        "imageSimilarityScore": doc.get("imageSimilarityScore", doc.get("visualScore", overall)),
        "textSimilarityScore": doc.get("textSimilarityScore", doc.get("visualScore", overall)),
        "locationScore": doc.get("locationScore", doc.get("contextScore", overall)),
        "dateSimilarityScore": doc.get("dateSimilarityScore", doc.get("contextScore", overall)),
        "overallMatchScore": overall,
        "matchPercentage": doc.get("matchPercentage", overall),
        "visualScore": doc.get("visualScore", overall),
        "contextScore": doc.get("contextScore", overall),
        "matchedAttributes": doc.get("matchedAttributes", []),
        "agentReasoning": doc.get("agentReasoning", ""),
        "status": doc["status"],
        "createdAt": doc["createdAt"],
    }


def serialize_claim(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(doc["_id"]),
        "claimCode": doc["claimCode"],
        "matchId": str(doc["matchId"]),
        "lostItemId": str(doc["lostItemId"]),
        "foundItemId": str(doc["foundItemId"]),
        "claimantId": str(doc.get("userId") or doc.get("claimantId") or ""),
        "claimantName": doc["claimantName"],
        "claimantEmail": doc["claimantEmail"],
        "questions": doc.get("questions", []),
        "aiConfidence": doc.get("aiConfidence"),
        "aiAssessment": doc.get("aiAssessment"),
        "verificationStatus": doc.get("verificationStatus", "pending_answers"),
        "adminReviewStatus": doc.get("adminReviewStatus", "pending"),
        "status": doc["status"],
        "adminNote": doc.get("adminNote"),
        "reviewedBy": doc.get("reviewedBy"),
        "reviewedAt": doc.get("reviewedAt"),
        "createdAt": doc["createdAt"],
        "updatedAt": doc["updatedAt"],
    }


def serialize_notification(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(doc["_id"]),
        "userId": str(doc["userId"]),
        "type": doc.get("type", "system"),
        "title": doc["title"],
        "message": doc["message"],
        "link": doc.get("link", "/dashboard"),
        "isRead": bool(doc.get("isRead", False)),
        "createdAt": doc["createdAt"],
    }
